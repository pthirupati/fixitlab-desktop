"""Drive every lab through the code paths the app uses.

Scored lab:   start (API) -> check must FAIL -> apply the documented solution -> check must PASS -> session COMPLETED.
Practice lab: start (API) -> terminal / console / coding spec respond -> documented commands are understood -> check refuses to score.

Engine actions from the recipes are sent through ``/api/vmware/<console>/sessions/<sid>/action/``; terminal commands go over
the terminal websocket; code goes to ``code-validate`` / ``prompt-validate``; the verdict is always ``/api/labs/<sid>/validate/``.

Django must already be configured (see ``tools/verify_labs.py`` and ``tests/test_verify_labs_sample.py``).
"""
from __future__ import annotations

import asyncio
import contextlib
import importlib
import json
import re
import time
import traceback

from asgiref.sync import sync_to_async

ENGINE_MODULES = {
    "": "engine", **{k: f"{k}_engine" for k in (
        "k8s", "docker", "gpu", "netlab", "monitoring", "secops", "nmap", "otel", "mesh", "wireshark", "datascience", "aiml",
        "windows", "peoplesoft", "awx", "cicd", "terraform", "baremetal", "aws", "commvault", "netapp", "dellemc", "azure",
        "gcp", "openstack", "datacenter", "soc")}}


POWERED_OFF = "host is powered off"


def _login(console):
    """The sign-in screen each of these consoles shows before anything can be changed."""
    if console == "azure":
        from apps.vmware_sim import azure_ops
        return {"user": azure_ops.ADMIN_PRINCIPAL}
    return {"gcp": {"user": "admin@fixitlab.io"}, "soc": {"user": "analyst"}, "openstack": {"user": "admin"},
            "awx": {}, "baremetal": {}}.get(console)


def prepare():
    """Import the views (so they hold the real ``apply_action``) and switch off request throttling."""
    importlib.import_module("apps.vmware_sim.urls")
    from rest_framework.views import APIView
    APIView.check_throttles = lambda self, request: None
    # A learner waits a few seconds for a server to leave BUILD; the harness does not.
    for module in ("apps.vmware_sim.openstack_world", "apps.vmware_sim.openstack_engine"):
        importlib.import_module(module).PENDING_SECONDS = 0
    baremetal = importlib.import_module("apps.vmware_sim.baremetal_engine")
    baremetal.COMMISSION_SECONDS = baremetal.DEPLOY_SECONDS = 0.001          # zero would mean "never finishes"


class Client:
    def __init__(self, user):
        from rest_framework.test import APIClient
        self.user = user
        self.api = APIClient(HTTP_HOST="127.0.0.1")
        self.api.force_authenticate(user)

    def call(self, method, url, body=None):
        fn = getattr(self.api, method)
        r = fn(url, body, format="json") if body is not None else fn(url)
        try:
            return r.status_code, r.json()
        except Exception:
            return r.status_code, {"error": r.content[:200].decode(errors="replace")}


def record_changes() -> set:
    """Permit every change-controlled action and note its class, to generate the table of labs that need a change."""
    from apps.itsm import change, policy

    seen: set = set()

    def recording(session_id, action, target="", *, declared_only=False):
        info = change.scope(session_id) if session_id else {"controlled": False, "strict": []}
        if info["controlled"] and (action in policy.NORMAL or action in info["strict"]):
            seen.add(action)
        return None

    change.blocked = recording
    return seen


def console_url(console, sid):
    return f"/api/vmware/{console + '/' if console else ''}sessions/{sid}/"


@contextlib.contextmanager
def actions_over_http(client, sid):
    """While a recipe runs, every ``apply_action(sid, ...)`` it makes goes through the console's HTTP action endpoint."""
    patched, inside = [], [False]
    for console, name in ENGINE_MODULES.items():
        try:
            module = importlib.import_module(f"apps.vmware_sim.{name}")
        except ImportError:
            continue
        real = getattr(module, "apply_action", None)
        if real is None:
            continue

        def proxy(session_id, action, payload=None, *a, _real=real, _console=console, **kw):
            if inside[0] or str(session_id) != str(sid) or a or kw:
                return _real(session_id, action, payload, *a, **kw)
            inside[0] = True
            try:
                code, body = client.call("post", console_url(_console, sid) + "action/", {"action": action, "payload": payload or {}})
            finally:
                inside[0] = False
            if code == 200 and isinstance(body, dict):
                body.setdefault("ok", True)
                return body
            return {**(body if isinstance(body, dict) else {}), "ok": False, "http_status": code}

        module.apply_action = proxy
        patched.append((module, real))
    try:
        yield
    finally:
        for module, real in patched:
            module.apply_action = real


COMMAND_SECONDS = 30


class Terminal:
    """The terminal websocket, exactly as the lab page uses it."""

    def __init__(self, user, sid):
        from channels.testing import WebsocketCommunicator
        from rest_framework_simplejwt.tokens import AccessToken
        from config.asgi import application
        token = str(AccessToken.for_user(user))
        self.ws = WebsocketCommunicator(application, f"/ws/terminal/{sid}/", headers=[
            (b"host", b"127.0.0.1"), (b"origin", b"http://127.0.0.1"), (b"cookie", f"access_token={token}".encode())])
        self.n = 0

    async def open(self):
        ok, code = await self.ws.connect(timeout=20)
        if not ok:
            raise RuntimeError(f"terminal refused ({code})")
        return await self._read(None, quiet=0.4)

    async def _read(self, until, quiet=8.0):
        out = ""
        stop_at = time.monotonic() + COMMAND_SECONDS   # a program that keeps printing is never "quiet"
        for _ in range(3000):
            if time.monotonic() > stop_at:
                break
            try:  # not receive_from(): its timeout cancels the whole consumer
                message = await asyncio.wait_for(self.ws.output_queue.get(), quiet)
            except asyncio.TimeoutError:
                break
            if message["type"] == "websocket.close":
                out += f"<closed {message.get('code')}>"
                break
            try:
                out += json.loads(message.get("text") or "{}").get("output", "")
            except Exception:
                out += message.get("text") or ""
            if until and until in out:
                break
            if POWERED_OFF in out:
                quiet = 0.3                              # a powered-off host never runs the end marker; drain and stop
        return out

    async def run(self, line):
        """Type one command (or a multi-line block) and return what the terminal printed."""
        self.n += 1
        for part in str(line).split("\n"):
            await self.ws.send_json_to({"input": part + "\r"})
        await self.ws.send_json_to({"input": f"echo FXL''-{self.n}-END\r"})
        marker = f"FXL-{self.n}-END"
        out = await self._read(marker)
        if marker not in out and POWERED_OFF not in out:
            # still running (ping without -c, tail -f): press Ctrl-C, as the learner would
            await self.ws.send_json_to({"input": "\x03"})
            await self.ws.send_json_to({"input": f"echo FXL''-{self.n}-END\r"})
            out += await self._read(marker)
        return out.split("echo FXL''-")[0]

    async def close(self):
        with contextlib.suppress(Exception):
            await self.ws.disconnect(timeout=10)


class Runner:
    def __init__(self, user):
        self.client = Client(user)
        self.user = user
        self.loop = asyncio.new_event_loop()

    # -- session ------------------------------------------------------------
    def start(self, scenario, result):
        code, body = self.client.call("post", f"/api/labs/{scenario.id}/start/")
        if code >= 300:
            result["failures"].append(f"start: HTTP {code} {str(body)[:200]}")
            return None
        sid = str(body.get("id") or body.get("session_id"))
        code, status = self.client.call("get", f"/api/labs/{sid}/status/")
        if code != 200 or status.get("status") != "RUNNING":
            result["failures"].append(f"start: status {code} {status.get('status')}")
        return sid

    def stop(self, sid):
        with contextlib.suppress(Exception):
            self.client.call("post", f"/api/labs/{sid}/stop/")

    # -- terminal -----------------------------------------------------------
    def terminal(self, sid, lines):
        """Returns [(line, output)] or raises."""
        async def go():
            term = Terminal(self.user, sid)
            try:
                banner = await term.open()
                out = [("", banner)]
                todo = await sync_to_async(lines)() if callable(lines) else lines
                for line in todo:
                    out.append((line, await term.run(line)))
                return out
            finally:
                await term.close()
        return self.loop.run_until_complete(go())

    # -- the solution the learner is shown ----------------------------------
    def shown_commands(self, scenario):
        """The commands in the solution as it is revealed, or None for a lab whose solution shows no command block.

        A lab of the registry (linux, rhel-linux, shell-script) must show one: that is what is typed to verify it.
        """
        from apps.labs import shown_solution
        from apps.labs.provisioner.simulation import linux_labs

        text = shown_solution.render(scenario, scenario.solution_explanation)
        commands = shown_solution.commands(text)
        if scenario.slug in linux_labs.LABS:
            if not commands:
                raise AssertionError("the shown solution has no commands")
            return commands
        # A two-ticket text where one ticket is written as steps, not commands, cannot be typed from the blocks alone.
        tickets = len(re.findall(r"^Ticket [A-Z] \(", text or "", re.M))
        if not commands or (text or "").count("Commands, in order:") < max(tickets, 1):
            return None
        return commands

    def type_shown(self, sid, commands):
        """Type the shown commands, filling <IP> and <COUNT> from what the first one prints, as the text says to."""
        if commands and commands[0].startswith("chg ") and any("<IP>" in c for c in commands):
            self.terminal(sid, commands[:1])
            commands = commands[1:]
        if any("<IP>" in c for c in commands):
            first, commands = self.terminal(sid, commands[:1])[1:], commands[1:]
            found = re.search(r"^\s*(\d+)\s+(\d+\.\d+\.\d+\.\d+)\s*$", first[0][1], re.M)
            assert found, f"the first shown command printed no count and address: {first[0][1][-300:]!r}"
            commands = [c.replace("<IP>", found[2]).replace("<COUNT>", found[1]) for c in commands]
            return first + self.terminal(sid, commands)[1:]
        return self.terminal(sid, commands)[1:]

    # -- scored labs --------------------------------------------------------
    def check(self, sid, solution, scenario):
        """Press "check" the way the lab page does. Returns (passed, body, status)."""
        if solution.kind == "code":
            files = solution.data
            if solution.starter:
                files = solution.starter
            code, body = self.client.call("post", f"/api/labs/{sid}/code-validate/", {"files": files})
        elif solution.kind == "prompt":
            code, body = self.client.call("post", f"/api/labs/{sid}/prompt-validate/",
                                          {"submissions": solution.starter or solution.data})
        else:
            code, body = self.client.call("post", f"/api/labs/{sid}/validate/")
        return bool(body.get("passed")), body, code

    def apply_cross(self, sid, solution, sides):
        """Play the named sides of a cross-technology lab through the same console APIs and terminal a learner uses."""
        from tests.test_crosstech_labs import CrossDriver
        driver = CrossDriver.__new__(CrossDriver)
        driver.sid, driver.host = str(sid), None
        for kind in sides:
            steps = solution.data[kind]
            kind = kind.split(":")[0]           # a tool visited twice is keyed "tool:2"
            if kind in ("linux", "k8s"):
                solution.transcript = self.terminal(sid, ["true", *steps])[1:]   # "true" absorbs a power-cycle reconnect
                continue
            console = "" if kind == "vmware" else kind
            self.client.call("get", console_url(console, sid))
            login = _login(console)
            if login is not None:
                code, body = self.client.call("post", console_url(console, sid) + "action/", {"action": "login", "payload": login})
                assert code == 200, f"sign in: HTTP {code} {body}"
            with actions_over_http(self.client, sid):
                driver.side(kind, steps)

    def apply(self, sid, solution):
        if solution.kind == "engine":
            self.client.call("get", console_url(solution.console, sid))
            login = _login(solution.console)
            if login is not None:
                code, body = self.client.call("post", console_url(solution.console, sid) + "action/", {"action": "login", "payload": login})
                assert code == 200, f"sign in: HTTP {code} {body}"
            with actions_over_http(self.client, sid):
                solution.apply(sid)
        elif solution.kind == "terminal":
            solution.apply_terminal(self, sid)

    def run_scored(self, scenario, solution):
        from apps.itsm import lab_steps
        from apps.labs.models import LabSession
        result = {"slug": scenario.slug, "tech": scenario.technology.slug, "scored": True, "failures": [],
                  "solution": solution.source if solution else None}
        if solution is None:
            result["failures"].append("unverified: no executable solution recorded")
        sid = None
        try:
            sid = self.start(scenario, result)
            if not sid or solution is None:
                return result
            # 1. the untouched lab must not pass
            if solution.kind == "code":
                spec = scenario.coding_spec or {}
                solution.starter = {f["path"]: f.get("content") or "" for f in spec.get("files") or []}
            elif solution.kind == "prompt":
                solution.starter = {k: "help me" for k in solution.data}
            elif solution.kind == "engine":
                self.client.call("get", console_url(solution.console, sid))
            passed, body, code = self.check(sid, solution, scenario)
            solution.starter = None
            if passed:
                result["failures"].append("fresh lab PASSES without any work")
                return result
            if code != 200:
                result["failures"].append(f"fresh check: HTTP {code} {str(body)[:200]}")
            steps = (scenario.guided_mode or {}).get("steps") or []
            if any(isinstance(s, dict) and s.get("command") == "check.sh" for s in steps):
                said = self.terminal(sid, ["check.sh"])[1][1]
                if "FAIL:" not in said:
                    result["failures"].append(f"check.sh in the terminal on the fresh lab: {said[-160:]!r}")
            # 2. the documented solution must pass. A console lab whose fix is change controlled presses Raise change
            # first; a lab solved from the shown commands types the `chg` line they start with.
            typed = solution.kind == "terminal" and self.shown_commands(scenario)
            if lab_steps.actions_for(scenario.slug) and not typed:
                code, body = self.client.call("post", f"/api/itsm/sessions/{sid}/change/", {"wait": True})
                if code != 201:
                    result["failures"].append(f"raise change: HTTP {code} {str(body)[:200]}")
            if solution.kind == "cross":
                sides = list(solution.data)
                self.apply_cross(sid, solution, sides[:1])
                if self.check(sid, solution, scenario)[0]:
                    result["failures"].append(f"passes with only the {sides[0]} side done")
                    return result
                self.apply_cross(sid, solution, sides[1:])
            else:
                # Terminal labs are solved with the text the learner sees, not with the internal answer key.
                shown = self.shown_commands(scenario) if solution.kind == "terminal" else None
                if shown:
                    result["solution"] = "shown solution"
                    solution.transcript = self.type_shown(sid, shown)
                else:
                    self.apply(sid, solution)
            passed, body, code = self.check(sid, solution, scenario)
            if not passed:
                why = body.get("output") or body.get("error") or body.get("message")
                failed = [t for t in body.get("tests") or body.get("results") or [] if isinstance(t, dict) and not t.get("passed")]
                todo = [i for i in body.get("checklist") or [] if isinstance(i, dict) and not (i.get("done") or i.get("passed"))]
                result["failures"].append(f"solution does not pass: HTTP {code} {str(why)[:300]} {str(failed or todo)[:300]}")
                if solution.kind in ("terminal", "cross"):
                    result["transcript"] = [(line[:200], out[-400:]) for line, out in getattr(solution, "transcript", [])]
                return result
            lab = LabSession.objects.get(pk=sid)
            if lab.status != "COMPLETED" or not lab.validation_passed:
                result["failures"].append(f"passed but session is {lab.status}")
        except Exception as exc:
            tail = traceback.extract_tb(exc.__traceback__)[-1]
            result["failures"].append(f"{type(exc).__name__}: {str(exc)[:300]} [{tail.filename.split('/')[-1]}:{tail.lineno}]")
        finally:
            if sid:
                self.stop(sid)
        return result
