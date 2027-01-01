#!/usr/bin/env python3
"""Start the PACKAGED app, open every page, and measure what it costs.

    python tools/measure_app.py --app desktop-app/dist/linux-unpacked --smoke          # every page, fail on errors
    python tools/measure_app.py --app desktop-app/dist/mac-arm64/FixItLab.app --json perf.json --soak 12
        --installer 'desktop-app/dist/*.dmg' --budgets tools/perf_budgets.json

The window is driven over Chromium's remote debugging port, which a packaged Electron app accepts. Everything runs in a
throwaway data folder. Needs psutil and websocket-client. On Linux without a screen run it under xvfb-run.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
from pathlib import Path

import psutil
import websocket  # websocket-client

MB = 1024 * 1024

# Counts what a page leaves running: it is added before any of the app's own scripts.
PROBE = r"""
(() => {
  const p = window.__probe = { intervals: new Map(), timeouts: new Set(), raf: 0, sockets: new Set(), contexts: 0, gl: 0, workers: 0 }
  const si = window.setInterval, ci = window.clearInterval, st = window.setTimeout, ct = window.clearTimeout
  const raf = window.requestAnimationFrame
  const where = () => (new Error().stack || '').split('\n').slice(2, 5).map((s) => s.trim()).join(' < ')
  window.setInterval = function (fn, ms, ...a) { const id = si.call(window, fn, ms, ...a); p.intervals.set(id, `${ms}ms ${where()}`); return id }
  window.clearInterval = function (id) { p.intervals.delete(id); return ci.call(window, id) }
  window.setTimeout = function (fn, ms, ...a) {
    if (typeof fn !== 'function') return st.call(window, fn, ms, ...a)
    const id = st.call(window, (...x) => { p.timeouts.delete(id); fn(...x) }, ms, ...a); p.timeouts.add(id); return id
  }
  window.clearTimeout = function (id) { p.timeouts.delete(id); return ct.call(window, id) }
  window.requestAnimationFrame = function (fn) { p.raf++; return raf.call(window, fn) }
  const WS = window.WebSocket
  window.WebSocket = class extends WS { constructor(...a) { super(...a); p.sockets.add(this); this.addEventListener('close', () => p.sockets.delete(this)) } }
})()
"""


class Page:
    def __init__(self, url: str):
        self.ws = websocket.create_connection(url, timeout=60, suppress_origin=True, max_size=None)
        self.seq = 0
        self.errors: list[str] = []
        self.requests: dict[str, str] = {}
        self.inflight: set[str] = set()
        self.request_log: list[tuple[float, str]] = []
        self.ws_frames = 0

    def _event(self, msg: dict) -> None:
        method, p = msg.get("method"), msg.get("params", {})
        if method == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            text = d.get("exception", {}).get("description") or d.get("text", "")
            self.errors.append("exception: " + text[:600])
        elif method == "Runtime.consoleAPICalled" and p.get("type") == "error":
            text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
            self.errors.append("console: " + text[:600])
        elif method == "Log.entryAdded" and p["entry"].get("level") == "error":
            e = p["entry"]
            if e.get("source") != "network":  # seen as responses below, with their address
                self.errors.append(f"log: {e.get('text', '')[:400]} {e.get('url', '')}")
        elif method == "Network.requestWillBeSent":
            url = p["request"]["url"]
            self.requests[p["requestId"]] = url
            self.inflight.add(p["requestId"])
            if not url.startswith("data:"):
                self.request_log.append((time.monotonic(), url))
        elif method == "Network.responseReceived":
            status, url = p["response"]["status"], p["response"]["url"]
            if status >= 400:
                self.errors.append(f"http {status}: {short(url)}")
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            self.inflight.discard(p["requestId"])
            if method == "Network.loadingFailed" and not p.get("canceled") and "ERR_ABORTED" not in p.get("errorText", ""):
                self.errors.append(f"failed: {p.get('errorText')} {short(self.requests.get(p['requestId'], ''))}")
        elif method and method.startswith("Network.webSocketFrame"):
            self.ws_frames += 1
        elif method == "Page.javascriptDialogOpening":
            self.send_nowait("Page.handleJavaScriptDialog", {"accept": True})

    def send_nowait(self, method: str, params: dict | None = None) -> int:
        self.seq += 1
        self.ws.send(json.dumps({"id": self.seq, "method": method, "params": params or {}}))
        return self.seq

    def call(self, method: str, params: dict | None = None, timeout: float = 90) -> dict:
        wanted = self.send_nowait(method, params)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.ws.settimeout(max(0.1, end - time.monotonic()))
            msg = json.loads(self.ws.recv())
            if msg.get("id") == wanted:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})
            self._event(msg)
        raise TimeoutError(method)

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.ws.settimeout(left)
            try:
                self._event(json.loads(self.ws.recv()))
            except websocket.WebSocketTimeoutException:
                return

    def js(self, expression: str, timeout: float = 90):
        r = self.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True},
                      timeout=timeout)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "script failed")[:500])
        return r.get("result", {}).get("value")

    def settle(self, quiet: float = 0.8, limit: float = 25) -> float:
        """Wait until the page has nothing loading. Returns the seconds it took."""
        began = time.monotonic()
        calm = None
        while time.monotonic() - began < limit:
            self.pump(0.1)
            busy = self.inflight or self.js(
                "!!document.querySelector('.animate-spin') || document.readyState !== 'complete'")
            if busy:
                calm = None
            elif calm is None:
                calm = time.monotonic()
            elif time.monotonic() - calm >= quiet:
                return round(calm - began, 2)
        return round(time.monotonic() - began, 2)


def short(url: str) -> str:
    parts = url.split("/", 3)
    return "/" + parts[3] if url.startswith("http") and len(parts) > 3 else url[:200]


# ---------------------------------------------------------------- processes

def find_executable(app: Path) -> Path:
    if app.is_file():
        return app
    if app.suffix == ".app":
        return app / "Contents" / "MacOS" / "FixItLab"
    for name in ("FixItLab.exe", "fixitlab-desktop", "FixItLab"):
        if (app / name).is_file():
            return app / name
    raise SystemExit(f"no app executable in {app}")


def tree(root: psutil.Process) -> list[psutil.Process]:
    try:
        return [root, *root.children(recursive=True)]
    except psutil.Error:
        return []


def kind(p: psutil.Process) -> str:
    try:
        name, cmd = p.name().lower(), " ".join(p.cmdline())
    except psutil.Error:
        return "gone"
    if "fixitlab-backend" in name or "fixitlab-backend" in cmd.split(" --")[0]:
        return "engine"
    for flag in ("renderer", "gpu-process", "utility", "zygote", "crashpad-handler"):
        if f"--type={flag}" in cmd:
            return flag.split("-")[0]
    return "main" if "fixitlab" in name else "other:" + name


class Tree:
    """The app and everything it started."""

    def __init__(self, pid: int):
        self.root = psutil.Process(pid)
        self.kinds: dict[int, str] = {}

    def members(self) -> list[tuple[psutil.Process, str]]:
        out = []
        for p in tree(self.root):
            if p.pid not in self.kinds:
                self.kinds[p.pid] = kind(p)
            out.append((p, self.kinds[p.pid]))
        return out

    def memory(self) -> dict:
        total = {"rss_mb": 0.0, "private_mb": 0.0, "processes": 0, "threads": 0, "handles": 0}
        by: dict[str, float] = {}
        engine_threads = engine_handles = engine_children = 0
        for p, k in self.members():
            try:
                rss = p.memory_info().rss
                try:
                    private = p.memory_full_info().uss
                except (psutil.Error, AttributeError):
                    private = rss
                threads = p.num_threads()
                try:
                    handles = p.num_handles() if os.name == "nt" else p.num_fds()
                except (psutil.Error, AttributeError):
                    handles = 0
            except psutil.Error:
                continue
            total["rss_mb"] += rss / MB
            total["private_mb"] += private / MB
            total["processes"] += 1
            total["threads"] += threads
            total["handles"] += handles
            by[k] = by.get(k, 0) + private / MB
            if k == "engine":
                engine_threads += threads
                engine_handles += handles
                engine_children += 1
        return {**{n: round(v, 1) if isinstance(v, float) else v for n, v in total.items()},
                "private_by_kind_mb": {k: round(v, 1) for k, v in sorted(by.items())},
                "engine_threads": engine_threads, "engine_handles": engine_handles, "engine_processes": engine_children}

    def cpu_seconds(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for p, k in self.members():
            try:
                t = p.cpu_times()
            except psutil.Error:
                continue
            out[k] = out.get(k, 0.0) + t.user + t.system
        return out

    def cpu(self, page: Page, window: float) -> dict:
        """Percent of one core used over `window` seconds, and what the page asked for meanwhile."""
        before = self.cpu_seconds()
        raf0 = page.js("window.__probe ? window.__probe.raf : 0")
        began, frames = time.monotonic(), page.ws_frames
        page.pump(window)
        lasted = time.monotonic() - began
        after = self.cpu_seconds()
        by = {k: round(max(0.0, v - before.get(k, 0.0)) * 100 / lasted, 1) for k, v in after.items()}
        asked = [short(u).split("?")[0] for t, u in page.request_log if t >= began]
        counts: dict[str, int] = {}
        for u in asked:
            counts[u] = counts.get(u, 0) + 1
        return {"cpu_percent": round(sum(by.values()), 1), "cpu_by_kind": {k: v for k, v in by.items() if v},
                "requests": len(asked), "request_paths": dict(sorted(counts.items(), key=lambda kv: -kv[1])[:6]),
                "ws_frames": page.ws_frames - frames,
                "raf_per_s": round((page.js("window.__probe ? window.__probe.raf : 0") - raf0) / lasted, 1),
                "window_s": round(lasted, 1),
                "animations": page.js("document.getAnimations().filter((a) => a.playState === 'running').length")}


# ---------------------------------------------------------------- the app

class App:
    def __init__(self, exe: Path, work: Path):
        self.exe, self.work = exe, work
        self.page: Page | None = None
        self.proc: subprocess.Popen | None = None
        self.token = ""

    def start(self, timeout: float = 240) -> float:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            debug = s.getsockname()[1]
        env = {**os.environ, "FIXITLAB_DATA_DIR": str(self.work / "data"), "FIXITLAB_LAB_RUNTIME": "simulation"}
        for name in ("FIXITLAB_SMOKE_TEST", "FIXITLAB_LAUNCH_TOKEN", "ELECTRON_RUN_AS_NODE"):
            env.pop(name, None)
        argv = [str(self.exe), f"--remote-debugging-port={debug}", f"--user-data-dir={self.work / 'profile'}"]
        if sys.platform == "linux":
            argv.append("--no-sandbox")
        out = (self.work / "app.log").open("ab")
        began = time.monotonic()
        self.proc = subprocess.Popen(argv, env=env, stdout=out, stderr=subprocess.STDOUT)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() - began < timeout:
            if self.proc.poll() is not None:
                raise RuntimeError(f"the app left with code {self.proc.returncode}")
            try:
                with opener.open(f"http://127.0.0.1:{debug}/json/list", timeout=2) as r:
                    targets = json.load(r)
                target = next((t for t in targets if t["type"] == "page" and t["url"].startswith(("data:", "http:"))), None)
                if target:
                    self.page = Page(target["webSocketDebuggerUrl"])
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.05)
        else:
            raise RuntimeError("no window appeared")
        window = time.monotonic() - began
        page = self.page
        while time.monotonic() - began < timeout:
            try:
                if page.js("location.protocol") == "http:" and page.js(
                        "!!document.querySelector('main, h1, form') && !document.body.innerText.includes('Starting FixItLab')",
                        timeout=15):
                    break
            except (RuntimeError, TimeoutError):
                pass  # the splash page is being replaced
            time.sleep(0.05)
        else:
            raise RuntimeError("the app's first screen did not appear")
        self.seconds_to_window = round(window, 2)
        return round(time.monotonic() - began, 2)

    def watch(self) -> None:
        page = self.page
        for domain in ("Runtime", "Log", "Page"):
            page.call(f"{domain}.enable")
        # Without these the debugger keeps a copy of every answer inside the page's process, which reads as a leak.
        page.call("Network.enable", {"maxTotalBufferSize": 0, "maxResourceBufferSize": 0, "maxPostDataSize": 0})
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": PROBE})
        page.call("Page.reload")
        page.pump(1.5)
        page.settle()

    def api(self, path: str, body=None, method: str = ""):
        """A request made by the page itself, so that it carries the launch token."""
        method = method or ("POST" if body is not None else "GET")
        headers = {"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        options = {"method": method, "headers": headers, "credentials": "include"}
        if body is not None:
            options["body"] = json.dumps(body)
        r = self.page.js(f"fetch({json.dumps(path)}, {json.dumps(options)}).then(async (r) => "
                         "({status: r.status, body: await r.text()}))")
        try:
            return r["status"], json.loads(r["body"])
        except (ValueError, TypeError, KeyError):
            return r.get("status", 0), None

    def first_run(self) -> None:
        self.api("/api/desktop/setup/", {"setup_complete": True, "version_report": "no", "interview_llm": "builtin"})
        _, session = self.api("/api/desktop/session/", {})
        self.token = (session or {}).get("access", "")
        self.goto("/dashboard", reload=True)
        self.page.js("[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Skip for now')?.click()")
        self.page.settle()

    def goto(self, route: str, reload: bool = False) -> float:
        if reload:
            self.page.js(f"location.assign({json.dumps(route)})")
            self.page.pump(0.5)
        else:
            self.page.js(f"window.history.pushState({{}}, '', {json.dumps(route)}); "
                         "window.dispatchEvent(new PopStateEvent('popstate'))")
            self.page.pump(0.15)
        return self.page.settle()

    def counters(self) -> dict:
        page = self.page
        page.call("HeapProfiler.collectGarbage")
        page.call("HeapProfiler.collectGarbage")
        dom = page.call("Memory.getDOMCounters")
        heap = page.call("Runtime.getHeapUsage")
        probe = page.js("window.__probe ? {intervals: window.__probe.intervals.size, timeouts: window.__probe.timeouts.size,"
                        " sockets: window.__probe.sockets.size} : {}")
        return {"js_heap_mb": round(heap["usedSize"] / MB, 1), "dom_nodes": dom["nodes"], "documents": dom["documents"],
                "listeners": dom["jsEventListeners"], **probe}

    def intervals(self) -> list[str]:
        return self.page.js("window.__probe ? [...window.__probe.intervals.values()] : []")

    def stop(self) -> dict:
        """Quit as a person would, and see that nothing is left behind."""
        if not self.proc or self.proc.poll() is not None:
            return {}
        members = tree(psutil.Process(self.proc.pid))
        began = time.monotonic()
        try:
            self.page.send_nowait("Runtime.evaluate", {"expression": "window.close()"})
            if sys.platform == "darwin":  # closing the window leaves a Mac app running
                time.sleep(0.5)
                self.proc.terminate()
        except (OSError, websocket.WebSocketException):
            self.proc.terminate()
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            pass
        seconds = round(time.monotonic() - began, 2)
        time.sleep(3)
        left = [p for p in members if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]
        names = []
        for p in left:
            try:
                names.append(f"{p.name()} {' '.join(p.cmdline())[:120]}")
                p.kill()
            except psutil.Error:
                pass
        return {"quit_seconds": seconds, "left_behind": names}


# ---------------------------------------------------------------- what to open

STATIC_ROUTES = [
    "/", "/dashboard", "/technologies", "/simulators", "/scenarios", "/jira", "/cmdb", "/datacenter-estate",
    "/tutorials", "/tutorials/learn", "/certifications", "/kubernetes", "/playgrounds", "/journeys", "/projects",
    "/bookmarks", "/notes", "/notifications", "/lab-history", "/achievements", "/profile", "/desktop", "/workspaces",
    "/technologies/aws", "/technologies/linux", "/about", "/support", "/faq", "/terms", "/privacy", "/interviews", "/interviews/setup", "/vmware-sim",
]
# The labs whose CPU and memory are measured; every technology that has a lab is opened.
MEASURED = {"linux", "kubernetes", "docker", "vmware", "windows", "aws", "networking", "terraform", "datacenter",
            "gpu", "baremetal", "database", "openstack", "azure", "gcp"}
SOAKED = ("linux", "kubernetes", "windows", "docker", "vmware", "aws")


def rows(payload) -> list:
    if isinstance(payload, dict):
        payload = payload.get("results") or payload.get("scenarios") or payload.get("items") or []
    return payload if isinstance(payload, list) else []


def first_slug(payload) -> str:
    """The first "slug" anywhere in an answer: the listings group and page their rows differently."""
    if isinstance(payload, dict):
        if isinstance(payload.get("slug"), str) and payload["slug"]:
            return payload["slug"]
        payload = list(payload.values())
    for item in payload if isinstance(payload, list) else []:
        if found := first_slug(item):
            return found
    return ""


def detail_routes(app: App) -> list[str]:
    out = []
    for listing, prefix in (
            ("/api/technologies/", "/technologies/"), ("/api/scenarios/?page_size=1", "/scenarios/"),
            ("/api/tutorials/", "/tutorials/"), ("/api/tutorials/lessons/", "/tutorials/learn/"),
            ("/api/certifications/", "/certifications/"), ("/api/playgrounds/", "/playgrounds/"),
            ("/api/journeys/", "/journeys/"), ("/api/projects/", "/projects/")):
        status, data = app.api(listing)
        if slug := first_slug(data):
            out.append(prefix + slug)
        else:
            print(f"no detail page to open under {prefix} (listing answered {status})", flush=True)
    return out


def technologies(app: App) -> list[str]:
    _, data = app.api("/api/technologies/")
    return [t["slug"] for t in rows(data) if t.get("slug")]


def open_route(app: App, route: str, watch: float = 0) -> dict:
    page = app.page
    page.errors.clear()
    took = app.goto(route)
    text = page.js("document.body.innerText") or ""
    result = {"route": route, "settle_s": took, "chars": len(text)}
    broken = [m for m in ("Something went wrong", "hit a problem", "could not load", "Couldn't load", "Failed to load")
              if m.lower() in text.lower()]
    if broken:
        result["broken"] = broken + [text[:300]]
    if len(text.strip()) < 20 and not page.js("!!document.querySelector('canvas, iframe, .xterm')"):
        result["broken"] = ["blank page"]
    if watch:
        result.update(app.tree.cpu(page, watch))
        result["intervals"] = app.intervals()
    result["errors"] = list(dict.fromkeys(page.errors))[:8]
    return result


def start_lab(app: App, technology: str, number: int = 0):
    _, data = app.api(f"/api/scenarios/?technology_slug={technology}&page_size=8")
    found = [s for s in rows(data) if s.get("id")]
    if not found:
        return None, None
    scenario = found[number % len(found)]
    status, session = app.api(f"/api/labs/{scenario['id']}/start/", {})
    return (session or {}).get("id") or (session or {}).get("session_id"), scenario


def poke(app: App) -> None:
    """Type into whatever terminal the page has, as a learner would."""
    page = app.page
    if page.js("!!document.querySelector('.xterm-helper-textarea')"):
        page.js("document.querySelector('.xterm-helper-textarea').focus()")
        for command in ("ls -la", "ps aux", "help"):
            page.call("Input.insertText", {"text": command})
            for t in ("keyDown", "keyUp"):
                page.call("Input.dispatchKeyEvent", {"type": t, "key": "Enter", "code": "Enter",
                                                     "windowsVirtualKeyCode": 13, "text": "\r" if t == "keyDown" else ""})
            page.pump(0.4)


def vmmap(app: App) -> list[str]:
    """Where the engine's memory is, by macOS region type (for finding what grows)."""
    for p, k in app.tree.members():
        if k == "engine":
            done = subprocess.run(["/usr/bin/vmmap", "-summary", str(p.pid)], capture_output=True, text=True, timeout=120)
            lines = (done.stdout or done.stderr).splitlines()
            print("\n".join(lines), flush=True)
            return lines
    return []


def disk(folder: Path) -> dict:
    size = files = cache_files = 0
    by: dict[str, float] = {}
    for f in folder.rglob("*"):
        try:
            if f.is_file():
                n = f.stat().st_size
                size += n
                files += 1
                top = f.relative_to(folder).parts[0]
                by[top] = by.get(top, 0) + n / MB
                cache_files += f.suffix == ".djcache"
        except OSError:
            continue
    return {"data_mb": round(size / MB, 1), "files": files, "cache_entries": cache_files,
            "by_top_mb": {k: round(v, 1) for k, v in by.items() if v >= 0.1}}


def sizes(app_path: Path, installers: list[str]) -> dict:
    def total(p: Path) -> float:
        return round(sum(f.stat().st_size for f in p.rglob("*") if f.is_file() and not f.is_symlink()) / MB, 1)

    root = app_path if app_path.is_dir() else app_path.parent
    resources = root / ("Contents/Resources" if root.suffix == ".app" else "resources")
    out = {"installed_mb": total(root), "installers_mb": {}}
    for pattern in installers:
        for name in glob.glob(pattern):
            out["installers_mb"][Path(name).name] = round(Path(name).stat().st_size / MB, 1)
    if resources.is_dir():
        out["app_asar_mb"] = round((resources / "app.asar").stat().st_size / MB, 2)
        backend = resources / "backend"
        out["engine_mb"] = total(backend)
        out["electron_mb"] = round(out["installed_mb"] - out["engine_mb"], 1)
        parts = {}
        internal = backend / "_internal"
        for child in (internal if internal.is_dir() else backend).iterdir():
            parts[child.name] = total(child) if child.is_dir() else round(child.stat().st_size / MB, 1)
        out["engine_parts_mb"] = dict(sorted(parts.items(), key=lambda kv: -kv[1])[:25])
        biggest = sorted((f for f in backend.rglob("*") if f.is_file() and not f.is_symlink()),
                         key=lambda f: -f.stat().st_size)[:25]
        out["biggest_files_mb"] = {str(f.relative_to(backend)): round(f.stat().st_size / MB, 1) for f in biggest}
    return out


# ---------------------------------------------------------------- the run

def components(app: App, report: dict) -> None:
    """Download every optional component inside the packaged app and use it (needs the internet)."""
    app.start()
    app.watch()
    app.first_run()
    failed = []
    for name in ("go", "typescript", "postgres", "linux"):
        status, job = app.api("/api/desktop/components/", {"id": name})
        for _ in range(900):
            if status >= 400 or job.get("state") != "running":
                break
            time.sleep(1)
            status, job = app.api(f"/api/desktop/jobs/{job['id']}/")
        print("component", name, status, job.get("state"), job.get("error"), flush=True)
        if job.get("state") != "done":
            failed.append(name)
    for slug, code, wanted in (
            ("go", 'package main\nimport "fmt"\nfunc main() { fmt.Println("FXL", 6*7) }', "FXL 42"),
            ("typescript", "const n: number = 42\nconsole.log(`FXL ${n}`)", "FXL 42"),
            ("postgres", "SELECT 6*7 AS fxl", "42")):
        status, result = app.api(f"/api/playgrounds/{slug}/run/", {"session": "packaged-smoke", "input": code})
        print("playground", slug, status, json.dumps(result)[:1500], flush=True)
        if not result.get("ok") or wanted not in json.dumps(result):
            failed.append(slug)
    app.goto("/real-linux")
    start = "[...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Start Linux' && !b.disabled)"
    for _ in range(60):  # the page is loaded on demand and enables the button once it knows the component is there
        app.page.pump(1)
        if app.page.js(f"Boolean({start})"):
            break
    app.page.js(f"{start}?.click()")
    booted = False
    for _ in range(240):
        app.page.pump(1)
        if "fixitlab:~#" in (app.page.js("document.querySelector('.xterm-rows')?.innerText") or "").replace("\xa0", " "):
            booted = True
            break
    print("real linux booted", booted, app.page.js("document.body.innerText")[-600:], flush=True)
    if not booted:
        failed.append("real-linux page")
    report["components_failed"] = failed
    if failed:
        raise SystemExit(f"components failed: {failed}")


def run(args, app: App, report: dict) -> None:
    ready = app.start()
    app.tree = Tree(app.proc.pid)
    report["startup"] = {"window_s": app.seconds_to_window, "first_screen_s": ready, **app.tree.memory()}
    app.watch()
    app.first_run()

    if not args.smoke:
        # A second, ordinary start: the first one unpacked the database.
        app.stop()
        ready = app.start()
        app.tree = Tree(app.proc.pid)
        report["second_start"] = {"window_s": app.seconds_to_window, "first_screen_s": ready}
        app.watch()
        app.first_run()
        app.goto("/dashboard")
        app.page.pump(args.settle)
        report["idle_dashboard"] = {**app.tree.cpu(app.page, args.window), **app.tree.memory(), **app.counters(),
                                    "intervals_live": app.intervals()}
        print("idle", json.dumps(report["idle_dashboard"]), flush=True)

    routes = STATIC_ROUTES + detail_routes(app)
    report["routes"] = []
    for route in routes:
        try:
            r = open_route(app, route, 0 if args.smoke else args.route_window)
        except Exception as exc:  # one page must not end the run
            r = {"route": route, "errors": [f"measuring failed: {exc}"]}
        report["routes"].append(r)
        print("route", json.dumps(r), flush=True)

    report["labs"] = []
    for technology in technologies(app):
        session = None
        try:
            app.goto("/dashboard")
            session, scenario = start_lab(app, technology)
            if scenario is None:
                print(f"no lab for {technology}", flush=True)
                continue
            if not session:
                report["labs"].append({"technology": technology, "skipped": f"lab did not start: {scenario.get('slug')}"})
                continue
            r = open_route(app, f"/lab/{session}")
            poke(app)
            app.page.pump(2)
            r["url"] = app.page.js("location.pathname")
            if not args.smoke and technology in MEASURED:
                r.update(app.tree.cpu(app.page, args.lab_window))
                r["memory"] = app.tree.memory()
                r["counters"] = app.counters()
                r["intervals"] = app.intervals()
            r.update({"technology": technology, "scenario": scenario.get("slug"),
                      "errors": list(dict.fromkeys(app.page.errors))[:8]})
            report["labs"].append(r)
            print("lab", json.dumps(r), flush=True)
        except Exception as exc:
            report["labs"].append({"technology": technology, "errors": [f"measuring failed: {exc}"]})
            traceback.print_exc()
        finally:
            if session:
                app.api(f"/api/labs/{session}/stop/", {})

    if args.soak:
        report["soak"] = []
        app.goto("/dashboard")
        report["soak"].append({"cycle": 0, **app.tree.memory(), **app.counters(), **disk(app.work / "data")})
        for cycle in range(1, args.soak + 1):
            for technology in SOAKED:
                session, _ = start_lab(app, technology, cycle)
                if not session:
                    continue
                try:
                    app.goto(f"/lab/{session}")
                    poke(app)
                finally:
                    app.goto("/dashboard")
                    app.api(f"/api/labs/{session}/stop/", {})
            for route in ("/vmware-sim", "/kubernetes", "/interviews", "/interviews/setup", "/playgrounds",
                          "/datacenter-estate", "/workspaces", "/scenarios", "/technologies/aws", "/dashboard"):
                app.goto(route)
            app.page.pump(3)
            point = {"cycle": cycle, **app.tree.memory(), **app.counters(), **disk(app.work / "data")}
            report["soak"].append(point)
            print("soak", json.dumps(point), flush=True)
        report["after_soak_idle"] = {**app.tree.cpu(app.page, args.window), "intervals": app.intervals()}
        app.page.pump(args.settle_after)
        report["after_soak_settled"] = {**app.tree.memory(), **app.counters()}
        if sys.platform == "darwin":
            report["engine_vmmap"] = vmmap(app)

    log = app.work / "data" / "logs" / "fixitlab.log"
    if log.exists():
        lines = log.read_text(errors="replace").splitlines()
        report["engine_errors"] = [ln[:300] for ln in lines if " ERROR " in ln or ln.startswith("Traceback")][:30]
    report["disk"] = disk(app.work / "data")


def failures(report: dict, allowed: list[str]) -> list[str]:
    out = []
    for item in report.get("routes", []) + report.get("labs", []):
        where = item.get("route") or item.get("technology")
        for e in item.get("errors", []):
            if not any(a in e for a in allowed):
                out.append(f"{where}: {e}")
        if item.get("broken"):
            out.append(f"{where}: {item['broken']}")
        if item.get("skipped"):
            out.append(f"{where}: {item['skipped']}")
    return out


def over_budget(report: dict, budgets: dict) -> list[str]:
    """Budgets name a value by its path in the report, per system: {"linux": {"startup.first_screen_s": 20}}."""
    out = []
    for path, limit in budgets.get({"Darwin": "mac", "Windows": "win"}.get(platform.system(), "linux"), {}).items():
        value = report
        for key in path.split("/"):
            if isinstance(value, list):
                value = value[-1] if key == "last" else value[int(key)]
            elif value and key == "largest_installer":
                value = max(value["installers_mb"].values(), default=None)
            else:
                value = (value or {}).get(key)
        if value is None:
            if path.split("/")[0] in report:  # a smoke run has no idle or soak figures to hold
                out.append(f"{path}: not measured")
        elif value > limit:
            out.append(f"{path}: {value} is over the budget of {limit}")
        else:
            print(f"budget ok: {path} {value} <= {limit}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--app", required=True, help="the unpacked app folder, .app, or executable")
    ap.add_argument("--installer", action="append", default=[])
    ap.add_argument("--json")
    ap.add_argument("--budgets")
    ap.add_argument("--allow", action="append", default=[], help="text of an error that is expected")
    ap.add_argument("--smoke", action="store_true", help="only open every page and lab; fail on errors")
    ap.add_argument("--soak", type=int, default=0)
    ap.add_argument("--components", action="store_true", help="only download and use the optional components")
    ap.add_argument("--settle", type=float, default=60)
    ap.add_argument("--settle-after", type=float, default=150)
    ap.add_argument("--window", type=float, default=30)
    ap.add_argument("--route-window", type=float, default=4)
    ap.add_argument("--lab-window", type=float, default=15)
    args = ap.parse_args()

    app_path = Path(args.app).resolve()
    work = Path(tempfile.mkdtemp(prefix="fxl-app-"))
    app = App(find_executable(app_path), work)
    report: dict = {"platform": f"{platform.system()} {platform.machine()}", "cpu_count": os.cpu_count(),
                    "ram_gb": round(psutil.virtual_memory().total / MB / 1024, 1)}
    if not args.smoke or args.budgets:
        report["size"] = sizes(app_path, args.installer)
        print("size", json.dumps(report["size"]), flush=True)
    crashed = None
    try:
        if args.components:
            components(app, report)
        else:
            run(args, app, report)
    except Exception as exc:
        crashed = f"the run did not finish: {exc}"
        traceback.print_exc()
    finally:
        try:
            report["quit"] = app.stop()
        except Exception:
            traceback.print_exc()
        log = work / "app.log"
        if crashed and log.exists():
            print(log.read_text(errors="replace")[-6000:])
        if args.json:
            Path(args.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
        shutil.rmtree(work, ignore_errors=True)

    print("startup", json.dumps(report.get("startup")), json.dumps(report.get("second_start")))
    print("quit", json.dumps(report.get("quit")))
    print("engine errors", json.dumps(report.get("engine_errors", []), indent=1))
    problems = [crashed] if crashed else []
    problems += failures(report, args.allow)
    if report.get("quit", {}).get("left_behind"):
        problems.append(f"processes left behind: {report['quit']['left_behind']}")
    if args.budgets:
        problems += over_budget(report, json.loads(Path(args.budgets).read_text()))
    for line in problems:
        print("FAIL " + line)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
