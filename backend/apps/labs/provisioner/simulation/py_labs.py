"""The Python project labs: a real project in /opt/app that is run, repaired and graded by behaviour.

`python3` in these labs runs the learner's files with the same sealed, sandboxed runner the coding labs use.  The
third-party packages the projects need (flask, requests) are small local stand-ins that only exist on the path after
`pip install`; Django's `manage.py` migration commands are modelled.  Check Solution runs the project and looks at what
it does, so no marker line or file name can pass a lab.
"""
from __future__ import annotations

import ast
import json
import os
import re
import secrets
import shutil
import sys
import tempfile

from common import learner_sandbox

from .lw_core import CmdOut, fail, ok

ROOT = "/opt/app"
PIP_VERSIONS = {"flask": "3.0.3", "requests": "2.32.3", "django": "5.0.6"}

NO_SANDBOX = f"This lab needs to run your Python code. {learner_sandbox.NO_SANDBOX}"
# The Django lab is graded from its models and migrations; nothing the learner wrote is executed.
_NO_EXECUTION = {"sim-python-django-migration"}


def can_run_python() -> bool:
    """Whether learner code can be run confined: a sandbox (system or WebAssembly) is switched on and usable."""
    from django.conf import settings

    return bool(getattr(settings, "LEARNER_CODE_SANDBOX", False)) and learner_sandbox.available()

# --------------------------------------------------------------------------- stand-in packages
# The hosts this lab world serves over HTTP. Anything else does not resolve: the sandbox has no network.
ENDPOINTS = {"inventory.local": {"/health": (200, '{"status": "ok"}')}}

_REQUESTS = '''
import json as _json
from urllib.parse import urlsplit as _urlsplit
_ENDPOINTS = ''' + repr(ENDPOINTS) + '''
class RequestException(IOError): pass
class ConnectionError(RequestException): pass
class HTTPError(RequestException):
    def __init__(self, *args, response=None):
        super().__init__(*args)
        self.response = response
class Timeout(RequestException): pass
class exceptions:
    RequestException, ConnectionError, HTTPError, Timeout = RequestException, ConnectionError, HTTPError, Timeout
class Response:
    def __init__(self, url, status, text):
        self.url, self.status_code, self.text, self.ok = url, status, text, status < 400
        self.content, self.headers = text.encode(), {}
    def json(self): return _json.loads(self.text)
    def raise_for_status(self):
        if not self.ok:
            raise HTTPError("%d Client Error: for url: %s" % (self.status_code, self.url), response=self)
def request(method, url, *a, **k):
    parts = _urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RequestException("Invalid URL %r: No scheme or host supplied" % url)
    host, path = parts.hostname, parts.path or "/"
    if host in ("localhost", "127.0.0.1"):
        raise ConnectionError("requests to a server running inside this lab is not supported; use curl in the terminal")
    if host not in _ENDPOINTS:
        raise ConnectionError("Failed to resolve %r: Name or service not known (url: %s)" % (host, url))
    if parts.port not in (None, 80) or parts.scheme != "http":
        raise ConnectionError("Connection to %s refused (url: %s)" % (host, url))
    if path not in _ENDPOINTS[host]:
        return Response(url, 404, "Not Found")
    if method.upper() not in ("GET", "HEAD"):
        return Response(url, 405, "Method Not Allowed")
    return Response(url, *_ENDPOINTS[host][path])
def get(url, *a, **k): return request("GET", url)
def head(url, *a, **k): return request("HEAD", url)
def post(url, *a, **k): return request("POST", url)
def put(url, *a, **k): return request("PUT", url)
def patch(url, *a, **k): return request("PATCH", url)
def delete(url, *a, **k): return request("DELETE", url)
class Session:
    def __init__(self): self.headers = {}
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def close(self): pass
    def request(self, method, url, *a, **k): return request(method, url)
    def get(self, url, *a, **k): return request("GET", url)
    def post(self, url, *a, **k): return request("POST", url)
    def put(self, url, *a, **k): return request("PUT", url)
    def delete(self, url, *a, **k): return request("DELETE", url)
'''

_FLASK = '''
import json, re, traceback
class _Request:
    method, args, headers, json, form = "GET", {}, {}, None, {}
    def get_json(self, *a, **k): return self.json
request = _Request()
class HTTPError(Exception):
    def __init__(self, code): self.code = code
def abort(code, *a, **k): raise HTTPError(code)
def jsonify(*a, **k): return dict(*a, **k) if (k or len(a) == 1 and isinstance(a[0], dict)) else list(a)
def render_template_string(text, **k):
    for key, value in k.items():
        text = text.replace("{{ %s }}" % key, str(value)).replace("{{%s}}" % key, str(value))
    return text
def url_for(name, **k): return "/" + name
class Response:
    def __init__(self, status, data): self.status_code, self.data = status, data.encode()
    @property
    def text(self): return self.data.decode()
    def get_json(self): return json.loads(self.text)
    @property
    def json(self): return self.get_json()
class _Client:
    def __init__(self, app): self.app = app
    def open(self, path, method="GET", json=None): return self.app._handle(path, method, json)
    def get(self, path, **k): return self.open(path, "GET")
    def post(self, path, **k): return self.open(path, "POST", k.get("json"))
class Flask:
    instances = []
    def __init__(self, name, *a, **k):
        self.name, self.routes, self.config, self.errors, self.testing = name, [], {}, {}, False
        Flask.instances.append(self)
    def route(self, rule, methods=None, **k):
        def add(fn):
            self.routes.append((rule, [m.upper() for m in (methods or ["GET"])], fn))
            return fn
        return add
    def get(self, rule, **k): return self.route(rule, ["GET"])
    def post(self, rule, **k): return self.route(rule, ["POST"])
    def errorhandler(self, code):
        def add(fn):
            self.errors[code] = fn
            return fn
        return add
    def before_request(self, fn): return fn
    def run(self, *a, **k): pass
    def test_client(self): return _Client(self)
    def _match(self, rule, path):
        names, pattern = [], ""
        for part in re.split(r"(<[^>]+>)", rule):
            if part.startswith("<"):
                kind, _, name = part[1:-1].rpartition(":")
                names.append((name, int if kind == "int" else str))
                pattern += r"(\\d+)" if kind == "int" else r"([^/]+)"
            else:
                pattern += re.escape(part)
        m = re.fullmatch(pattern, path)
        return None if not m else {n: t(v) for (n, t), v in zip(names, m.groups())}
    def _reply(self, value, status=200):
        if isinstance(value, Response): return value
        if isinstance(value, tuple): value, status = value[0], value[1]
        if isinstance(value, (dict, list)): value = json.dumps(value)
        if value is None:
            raise TypeError("The view function did not return a valid response. It returned None.")
        return Response(int(status), str(value))
    def _handle(self, path, method="GET", body=None):
        path, _, query = path.partition("?")
        request.method, request.json = method, body
        request.args = dict(p.partition("=")[::2] for p in query.split("&") if p)
        for rule, methods, fn in self.routes:
            found = self._match(rule, path or "/")
            if found is None: continue
            if method not in methods: return Response(405, "Method Not Allowed")
            try:
                return self._reply(fn(**found))
            except HTTPError as exc:
                handler = self.errors.get(exc.code)
                return self._reply(handler(exc), exc.code) if handler else Response(exc.code, "Error %s" % exc.code)
            except Exception:
                self.last_traceback = traceback.format_exc()
                return Response(500, "Internal Server Error")
        handler = self.errors.get(404)
        return self._reply(handler(None), 404) if handler else Response(404, "Not Found")
'''

STUBS = {"flask": _FLASK, "requests": _REQUESTS}

# --------------------------------------------------------------------------- the broken projects
LABS = {
    "sim-python-syntax-error": {
        "readme": "python3 main.py stops with a SyntaxError. Fix main.py so it runs and prints the total.\n",
        "files": {"main.py": 'def total(prices)\n    return sum(prices)\n\n\nif __name__ == "__main__":\n'
                             '    print("total:", total([10, 20, 30]))\n'},
    },
    "sim-python-pip-missing": {
        "readme": "python3 main.py fails with ModuleNotFoundError. Install what the project needs (see requirements.txt).\n",
        "files": {"requirements.txt": "requests\n",
                  "main.py": 'import requests\n\nreply = requests.get("http://inventory.local/health")\n'
                             'print("inventory:", reply.json()["status"])\n'},
    },
    "sim-python-env-missing": {
        "readme": "The service needs a setting from its environment before it can start. The value for this lab is in\n"
                  "/etc/app/api.key. Set the variable in the shell environment (export) and start: python3 main.py\n",
        "files": {"main.py": 'import os\n\nAPI_KEY = os.environ["APP_API_KEY"]\n\n'
                             'print("service started with a %d character key" % len(API_KEY))\n'},
        "extra": {"/etc/app/api.key": "k-7f3a9c21d4\n"},
    },
    "sim-python-circular-import": {
        "readme": "python3 main.py fails on import. Break the cycle between the modules; main.py must print the total.\n",
        "files": {
            "orders.py": 'from billing import tax_for\n\nTAX_RATE = 0.2\n\n\ndef order_total(amount):\n'
                         '    return amount + tax_for(amount)\n',
            "billing.py": 'from orders import TAX_RATE\n\n\ndef tax_for(amount):\n    return round(amount * TAX_RATE, 2)\n',
            "main.py": 'from orders import order_total\n\nprint("total:", order_total(100))\n'},
    },
    "sim-python-flask-500": {
        "readme": "GET /users/2 answers 500. Start the app (python3 app.py &), reproduce with\n"
                  "curl -i http://localhost:5000/users/2, read the traceback, and fix app.py. Every known user must\n"
                  "answer 200 with its name and an unknown user id must answer 404.\n",
        "packages": ["flask"],
        "files": {"app.py": 'from flask import Flask, abort, jsonify\n\napp = Flask(__name__)\n\nUSERS = {\n'
                            '    1: {"name": "asha", "contact": {"email": "asha@example.com"}},\n'
                            '    2: {"name": "ravi"},\n}\n\n\n@app.route("/users/<int:user_id>")\ndef get_user(user_id):\n'
                            '    user = USERS[user_id]\n'
                            '    return jsonify(name=user["name"], email=user["contact"]["email"])\n\n\n'
                            'if __name__ == "__main__":\n    app.run(port=5000)\n'},
    },
    "sim-python-memory-leak": {
        "readme": "Every request the service handles makes it use more memory. python3 app.py shows the growth. Fix\n"
                  "app.py so memory stays flat; handle(request_id) must keep returning 'ok <id>'.\n",
        "files": {"app.py": 'import tracemalloc\n\n_history = []\n\n\ndef handle(request_id):\n'
                            '    payload = "x" * 4096 + str(request_id)\n'
                            '    _history.append(payload)\n    return f"ok {request_id}"\n\n\n'
                            'if __name__ == "__main__":\n    tracemalloc.start()\n    for batch in range(1, 5):\n'
                            '        for i in range(500):\n            handle(i)\n'
                            '        print(f"after {batch * 500} requests: {tracemalloc.get_traced_memory()[0] // 1024} KiB held")\n'},
    },
    "sim-python-venv-broken": {
        "readme": "The project's virtual environment in .venv no longer works (it was built with a Python that has been\n"
                  "removed). Recreate it, install requirements.txt into it and run: .venv/bin/python main.py\n",
        "files": {"requirements.txt": "requests\n",
                  "main.py": 'import requests\n\nprint("inventory:", requests.get("http://inventory.local/health").json()["status"])\n',
                  ".venv/pyvenv.cfg": "home = /opt/python3.9/bin\nversion = 3.9.2\n",
                  ".venv/bin/python": "#!/opt/python3.9/bin/python3.9\n",
                  ".venv/bin/pip": "#!/opt/app/.venv/bin/python\n",
                  ".venv/bin/activate": "export VIRTUAL_ENV=/opt/app/.venv\n"},
    },
    "sim-python-django-migration": {
        "readme": "python3 report.py fails with a database error. Compare the models with the migrations\n"
                  "(python3 manage.py showmigrations), create what is missing and apply it.\n",
        "packages": ["django"],
        "files": {"manage.py": '#!/usr/bin/env python3\n"""Django management entry point."""\n',
                  "report.py": 'print("orders report")\n',
                  "shop/models.py": 'from django.db import models\n\n\nclass Order(models.Model):\n'
                                    '    customer = models.CharField(max_length=80)\n'
                                    '    total = models.DecimalField(max_digits=8, decimal_places=2)\n'
                                    '    status = models.CharField(max_length=20, default="new")\n',
                  "shop/migrations/__init__.py": "",
                  "shop/migrations/0001_initial.py": '# Generated by Django 5.0.6\nfields = ["id", "customer", "total"]\n'},
    },
    "create-flask-app-do": {
        "readme": "Build a small Flask service here: install flask, write an app with at least one route, start it\n"
                  "(flask --app app run &  or  python3 app.py &) and check the route with curl on port 5000.\n",
        "files": {},
    },
}


def has_lab(slug: str) -> bool:
    return slug in LABS


def data(state) -> dict:
    return state.__dict__.setdefault("py", {"packages": set(), "venvs": {}, "applied": set(), "server": None, "log": ""})


def _mkdirs(state, path: str) -> None:
    cur = ""
    for part in [p for p in path.split("/") if p]:
        cur += "/" + part
        if not state.is_dir(cur):
            state._mkdir(cur)


def seed(state, slug: str) -> None:
    """Plant the broken project (idempotent: a second shell on the same lab must not undo the learner's work)."""
    if state.__dict__.get("py_seeded"):
        return
    state.__dict__["py_seeded"] = True
    lab = LABS[slug]
    note = "" if slug in _NO_EXECUTION or can_run_python() else f"\nNOTE: {NO_SANDBOX}\n"
    files = {f"{ROOT}/README.md": lab["readme"] + note, **{f"{ROOT}/{k}": v for k, v in lab["files"].items()},
             **lab.get("extra", {})}
    for path, content in files.items():
        _mkdirs(state, path.rsplit("/", 1)[0])
        state.write_file(path, content)
    _mkdirs(state, ROOT)
    d = data(state)
    d["packages"].update(lab.get("packages", []))
    if slug == "sim-python-django-migration":
        d["applied"].add("0001_initial")
    state.cwd = ROOT


# --------------------------------------------------------------------------- running code
def project_files(state, root: str) -> dict[str, str]:
    prefix = root.rstrip("/") + "/"
    out = {}
    for path, node in state.vfs.items():
        if path.startswith(prefix) and isinstance(node, dict) and node.get("type") == "file" and "/.venv/" not in path:
            out[path[len(prefix):]] = node.get("content") or ""
        if len(out) >= 100:
            break
    return out


_MAX_PROJECT_FILES = 200
_MAX_PROJECT_BYTES = 2 * 1024 * 1024


def _changed_files(workdir: str, given: dict[str, str], internal: set[str]) -> tuple[dict[str, str], list[str]]:
    """({new or changed text file: content}, [deleted file]) after a run; the runner's own files are not the learner's."""
    changed: dict[str, str] = {}
    present: set[str] = set()
    total = 0
    for base, dirs, names in os.walk(workdir):
        dirs[:] = [d for d in dirs if d not in ("_site", "__pycache__")]
        for name in names:
            path = os.path.join(base, name)
            rel = os.path.relpath(path, workdir).replace(os.sep, "/")
            if rel in internal:
                continue
            present.add(rel)
            if len(present) > _MAX_PROJECT_FILES or os.path.islink(path) or not os.path.isfile(path):
                continue
            total += os.path.getsize(path)
            if total > _MAX_PROJECT_BYTES:
                continue
            try:
                with open(path, encoding="utf-8", newline="") as fh:
                    content = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
            if given.get(rel) != content:
                changed[rel] = content
    return changed, [rel for rel in given if rel not in present]


def run_python(files: dict[str, str], driver: str, packages=(), env: dict | None = None, timeout: int = 10,
               changes: dict | None = None):
    """(returncode, stdout, stderr, timed_out) of `driver` run inside a throwaway copy of the project."""
    from apps.labs import code_exec
    if not can_run_python():
        return 126, "", NO_SANDBOX, False
    workdir = tempfile.mkdtemp(prefix="fixitlab_pylab_")
    try:
        # A package the learner has not installed must be missing, whatever this computer's own Python has.
        everything = {**files, **{f"_site/{name}.py": STUBS[name] if name in packages and name in STUBS else
                                  f'raise ModuleNotFoundError("No module named {name!r}", name={name!r})\n'
                                  for name in PIP_VERSIONS}}
        for rel, content in everything.items():
            path = os.path.realpath(os.path.join(workdir, rel))
            if not path.startswith(os.path.realpath(workdir) + os.sep):
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
        harness = ("import os, sys, runpy, json, traceback\n"
                   f"ROOT = {learner_sandbox.guest_path(workdir)!r}\nos.chdir(ROOT)\nsys.path[:0] = [os.path.join(ROOT, '_site'), ROOT]\n"
                   f"os.environ.update({dict(env or {})!r})\n" + driver)
        launcher, payload = code_exec._seal_harness("python", harness)  # noqa: SLF001
        for name, source in {"_runner.py": launcher, **payload}.items():
            with open(os.path.join(workdir, name), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(source)
        try:
            rc, out, err, timed_out = code_exec._execute(  # noqa: SLF001
                "python", harness, "_runner.py", [sys.executable, "-I", "-B", os.path.join(workdir, "_runner.py")],
                workdir, timeout, limit_address_space=True, extra_files=None)
        except code_exec.InProcessExecutionForbidden:
            return 126, "", "the code sandbox is unavailable right now", False
        if changes is not None:
            internal = {"_runner.py", *payload}
            changes["changed"], changes["deleted"] = _changed_files(workdir, files, internal)
        hide = "/work/" if learner_sandbox.portable() else workdir + os.sep
        # The packaged app is its own interpreter; its launcher appends a line of its own to an uncaught traceback.
        err = re.sub(r"^\[PYI-\d+:\w+\][^\n]*(\n|$)", "", err or "", flags=re.M)
        return rc, (out or "").replace(hide, ROOT + "/"), err.replace(hide, ROOT + "/"), timed_out
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _script_driver(name: str, args: list[str]) -> str:
    return (f"sys.argv = {[name, *args]!r}\ntry:\n    runpy.run_path({name!r}, run_name='__main__')\n"
            "except SystemExit:\n    raise\nexcept SyntaxError as exc:\n"
            "    sys.stderr.write(''.join(traceback.format_exception_only(type(exc), exc)))\n    sys.exit(1)\n"
            "except BaseException:\n    kind, value, tb = sys.exc_info()\n"
            "    while tb and not tb.tb_frame.f_code.co_filename.startswith((ROOT, os.path.basename(ROOT))) and tb.tb_next:\n"
            "        if tb.tb_frame.f_code.co_filename == " + repr(name) + ":\n            break\n        tb = tb.tb_next\n"
            "    traceback.print_exception(kind, value, tb)\n    sys.exit(1)\n")


def _result(rc, out, err, timed_out) -> CmdOut:
    if timed_out:
        return fail((out + "\n^C\n(stopped: the program ran longer than 10 seconds)").strip(), 124)
    text = "\n".join(x.rstrip("\n") for x in (out, err) if x.strip())
    return CmdOut(text, rc or 0)


# --------------------------------------------------------------------------- interpreter, venv and pip
def _venv_of(state, program: str) -> str | None:
    """The venv a `python`/`pip` invocation uses: by path, else the activated one, else None (system)."""
    if "/" in program:
        full = state.resolve_path(program)
        m = re.match(r"(.*)/bin/[^/]+$", full)
        if m and (state.read_file(m.group(1) + "/pyvenv.cfg") is not None or m.group(1).endswith("venv")):
            return m.group(1)
        return None
    return state.env.get("VIRTUAL_ENV") or None


def _venv_problem(state, venv: str) -> str:
    cfg = state.read_file(venv + "/pyvenv.cfg")
    if cfg is None or state.read_file(venv + "/bin/python") is None:
        return f"bash: {venv}/bin/python: No such file or directory"
    home = re.search(r"home\s*=\s*(\S+)", cfg)
    if not home or home.group(1) != "/usr/bin":
        return f"bash: {venv}/bin/python: {home.group(1) if home else '?'}/python3.9: bad interpreter: No such file or directory"
    return ""


def _installed(state, venv: str | None) -> set:
    d = data(state)
    return d["venvs"].setdefault(venv, set()) if venv else d["packages"]


def make_venv(state, path: str) -> None:
    _mkdirs(state, path + "/bin")
    state.write_file(path + "/pyvenv.cfg", "home = /usr/bin\ninclude-system-site-packages = false\nversion = 3.11.6\n")
    state.write_file(path + "/bin/python", "#!/usr/bin/python3\n")
    state.write_file(path + "/bin/pip", f"#!{path}/bin/python\n")
    state.write_file(path + "/bin/activate", f"export VIRTUAL_ENV={path}\n")
    data(state)["venvs"][path] = set()


def cmd_pip(shell, args: list[str], venv: str | None) -> CmdOut:
    state = shell.state
    if venv:
        problem = _venv_problem(state, venv)
        if problem:
            return fail(problem, 127)
    have = _installed(state, venv)
    if not args:
        return fail("Usage:\n  pip <command> [options]\n\nCommands:\n  install, uninstall, freeze, list, show", 1)
    sub, rest = args[0], args[1:]
    if sub == "install":
        names = []
        it = iter(rest)
        for a in it:
            if a in ("-r", "--requirement"):
                name = next(it, "")
                text = state.read_file(name)
                if text is None:
                    return fail(f"ERROR: Could not open requirements file: [Errno 2] No such file or directory: '{name}'", 1)
                names += [x for x in text.split() if not x.startswith("#")]
            elif not a.startswith("-"):
                names.append(a)
        if not names:
            return fail('ERROR: You must give at least one requirement to install (see "pip help install")', 1)
        lines, new = [], []
        for spec in names:
            name = re.split(r"[=<>~!\[]", spec)[0].lower()
            if name not in PIP_VERSIONS:
                return fail(f"ERROR: Could not find a version that satisfies the requirement {spec} (from versions: none)\n"
                            f"ERROR: No matching distribution found for {spec}", 1)
            if name in have:
                lines.append(f"Requirement already satisfied: {name} in {venv or '/usr/local'}/lib/python3.11/site-packages")
                continue
            have.add(name)
            new.append(f"{name}-{PIP_VERSIONS[name]}")
            lines.append(f"Collecting {spec}")
        if new:
            lines.append("Successfully installed " + " ".join(new))
        return ok("\n".join(lines))
    if sub == "uninstall":
        names = [a.lower() for a in rest if not a.startswith("-")]
        out = [f"Successfully uninstalled {n}-{PIP_VERSIONS.get(n, '?')}" if n in have else
               f"WARNING: Skipping {n} as it is not installed." for n in names]
        have.difference_update(names)
        return ok("\n".join(out))
    if sub == "freeze":
        return ok("\n".join(f"{n}=={PIP_VERSIONS[n]}" for n in sorted(have)))
    if sub == "list":
        rows = [("Package", "Version"), ("-------", "-------"), ("pip", "24.0"),
                *((n, PIP_VERSIONS[n]) for n in sorted(have))]
        return ok("\n".join(f"{a:12} {b}" for a, b in rows))
    if sub == "show":
        name = rest[0].lower() if rest else ""
        if name not in have:
            return fail(f"WARNING: Package(s) not found: {name}", 1)
        return ok(f"Name: {name}\nVersion: {PIP_VERSIONS[name]}\nLocation: {venv or '/usr/local'}/lib/python3.11/site-packages")
    if sub in ("--version", "-V"):
        return ok(f"pip 24.0 from {venv or '/usr/local'}/lib/python3.11/site-packages/pip (python 3.11)")
    return fail(f'ERROR: unknown command "{sub}"', 1)


def cmd_python(shell, args: list[str], venv: str | None) -> CmdOut:
    state = shell.state
    if venv:
        problem = _venv_problem(state, venv)
        if problem:
            return fail(problem, 127)
    have = _installed(state, venv)
    opts = [a for a in args if a in ("-u", "-B", "-I")]
    args = args[len(opts):]
    if not args:
        return ok("Python 3.11.6\n(interactive mode is not available here; run a file or use python3 -c '...')")
    if args[0] in ("--version", "-V"):
        return ok("Python 3.11.6")
    if args[0] == "-m":
        module, rest = (args[1] if len(args) > 1 else ""), args[2:]
        if module == "venv":
            if not rest:
                return fail("usage: venv [-h] ENV_DIR [ENV_DIR ...]", 2)
            make_venv(state, state.resolve_path([a for a in rest if not a.startswith("-")][-1]))
            return ok("")
        if module == "pip":
            return cmd_pip(shell, rest, venv)
        if module == "flask":
            return cmd_flask(shell, rest, venv)
        if module == "py_compile":
            out = []
            for name in rest:
                source = state.read_file(name)
                if source is None:
                    out.append(f"[Errno 2] No such file or directory: '{name}'")
                    continue
                try:
                    compile(source, name, "exec")
                except SyntaxError as exc:
                    out.append(f'  File "{name}", line {exc.lineno}\n    {(exc.text or "").strip()}\nSyntaxError: {exc.msg}')
            return CmdOut("\n".join(out), 1 if out else 0)
        return fail(f"/usr/bin/python3: No module named {module}", 1)
    env = {k: v for k, v in state.env.items() if k.startswith(("APP_", "FLASK_", "DJANGO_", "PY"))}
    if args[0] == "-c":
        if len(args) < 2:
            return fail("Argument expected for the -c option", 2)
        if not can_run_python():
            return fail(f"python3: {NO_SANDBOX}", 126)
        files = project_files(state, state.cwd if state.cwd.startswith(ROOT) else ROOT)
        return _result(*run_python(files, f"exec(compile({args[1]!r}, '<string>', 'exec'), {{'__name__': '__main__'}})\n",
                                   have, env))
    target = state.resolve_path(args[0])
    source = state.read_file(target)
    if source is None:
        return fail(f"python3: can't open file '{target}': [Errno 2] No such file or directory", 2)
    if os.path.basename(target) == "manage.py":
        return cmd_manage(shell, args[1:], have)
    if os.path.basename(target) == "report.py" and data(state).get("slug") == "sim-python-django-migration":
        missing = _unapplied_fields(state)
        if missing:
            return fail("Traceback (most recent call last):\n  File \"/opt/app/report.py\", line 1, in <module>\n"
                        f"django.db.utils.OperationalError: no such column: shop_order.{missing[0]}", 1)
        return ok("orders report: 3 orders, 2 new, 1 shipped")
    if not can_run_python():
        return fail(f"python3: {NO_SANDBOX}", 126)
    root = ROOT if target.startswith(ROOT + "/") else target.rsplit("/", 1)[0] or "/"
    name = target[len(root):].lstrip("/")
    res = _result(*run_python(project_files(state, root), _script_driver(name, args[1:]), have, env))
    if res.code == 0 and re.search(r"\bFlask\(", source) and ".run(" in source:
        return _serve(state, name, have, res)
    return res


# --------------------------------------------------------------------------- flask
def _serve(state, name: str, have: set, printed: str) -> CmdOut:
    data(state)["server"] = {"module": name[:-3].replace("/", "."), "packages": set(have)}
    return ok((str(printed) + "\n" if printed else "") + f" * Serving Flask app '{name[:-3]}'\n"
              " * Running on http://127.0.0.1:5000\n(the server keeps running in this lab; send requests with curl)")


def cmd_flask(shell, args: list[str], venv: str | None) -> CmdOut:
    state = shell.state
    have = _installed(state, venv)
    if "flask" not in have:
        return fail("bash: flask: command not found", 127)
    target = state.env.get("FLASK_APP", "")
    rest = list(args)
    for flag in ("--app", "-A"):
        if flag in rest:
            i = rest.index(flag)
            target = rest[i + 1] if i + 1 < len(rest) else ""
            del rest[i:i + 2]
    if rest[:1] != ["run"]:
        return ok("Usage: flask [--app APP] run") if rest[:1] in ([], ["--help"]) else fail(f"Error: No such command '{rest[0]}'.", 2)
    name = (target.split(":")[0] or "app").removesuffix(".py") + ".py"
    if state.read_file(name) is None:
        return fail(f"Error: Could not import '{name[:-3]}'.", 2)
    if not can_run_python():
        return fail(f"flask: {NO_SANDBOX}", 126)
    res = _result(*run_python(project_files(state, state.cwd), f"import {name[:-3]}\n", have))
    return res if res.code else _serve(state, name, have, "")


def _request(state, path: str, method: str):
    """(status, body, traceback) from the running server's current code, or None if nothing listens."""
    server = data(state).get("server")
    if not server:
        return None
    token = secrets.token_hex(16)
    driver = (f"import importlib\nmodule = importlib.import_module({server['module']!r})\nimport flask\n"
              "app = flask.Flask.instances[-1]\n"
              f"reply = app.test_client().open({path!r}, {method!r})\n"
              f"print({token!r} + json.dumps([reply.status_code, reply.text, getattr(app, 'last_traceback', '')]))\n")
    rc, out, err, timed_out = run_python(project_files(state, ROOT), driver, server["packages"])
    for line in out.splitlines():
        if line.startswith(token):
            return json.loads(line[len(token):])
    return [500, "Internal Server Error", err or "the application did not answer"]


def _curl_endpoint(args: list[str]):
    """A host this lab world serves answers curl the same way it answers the learner's program."""
    for arg in args:
        url = arg if "://" in arg else f"http://{arg}"
        match = re.match(r"(https?)://([^/:?#]+)(?::(\d+))?([^?#]*)", url)
        if not match or match[2] not in ENDPOINTS:
            continue
        if match[1] != "http" or match[3] not in (None, "80"):
            return fail(f"curl: (7) Failed to connect to {match[2]}: Connection refused", 7)
        status, body = ENDPOINTS[match[2]].get(match[4] or "/", (404, "Not Found"))
        if "%{http_code}" in " ".join(args):
            return ok(str(status))
        if status >= 400 and any(a.startswith("-") and not a.startswith("--") and "f" in a for a in args):
            return fail(f"curl: (22) The requested URL returned error: {status}", 22)
        head = f"HTTP/1.1 {status}\n\n" if "-i" in args or "-I" in args else ""
        return ok(head + ("" if "-I" in args else body))
    return None


def cmd_curl(shell, args: list[str]):
    served = _curl_endpoint(args)
    if served is not None:
        return served
    url = next((a for a in args if re.match(r"(https?://)?(localhost|127\.0\.0\.1):5000", a)), None)
    if url is None:
        return None
    method = args[args.index("-X") + 1].upper() if "-X" in args and args.index("-X") + 1 < len(args) else "GET"
    path = "/" + re.sub(r"^(https?://)?[^/]+/?", "", url)
    reply = _request(shell.state, path, method)
    if reply is None:
        return fail("curl: (7) Failed to connect to localhost port 5000 after 0 ms: Couldn't connect to server", 7)
    status, body, trace = reply
    if status == 500:
        data(shell.state)["log"] += f'ERROR in app: Exception on {path} [{method}]\n{trace}"{method} {path} HTTP/1.1" 500 -\n'
        shell.state.write_file(f"{ROOT}/flask.log", data(shell.state)["log"])
    flags = "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))
    if "w" in flags and "%{http_code}" in " ".join(args):
        return ok(str(status))
    head = f"HTTP/1.1 {status}\nServer: Werkzeug/3.0.3 Python/3.11.6\n\n" if "i" in flags or "I" in flags else ""
    if status >= 400 and "f" in flags:
        return fail(f"curl: (22) The requested URL returned error: {status}", 22)
    return ok(head + ("" if "I" in flags else body))


# --------------------------------------------------------------------------- django migrations (modelled)
def _model_fields(state) -> list[str]:
    try:
        tree = ast.parse(state.read_file(f"{ROOT}/shop/models.py") or "")
    except SyntaxError:
        return []
    return [t.id for c in tree.body if isinstance(c, ast.ClassDef) for s in c.body if isinstance(s, ast.Assign)
            and isinstance(s.value, ast.Call) and getattr(s.value.func, "attr", "").endswith("Field")
            for t in s.targets if isinstance(t, ast.Name)]


def _migrations(state) -> dict[str, list[str]]:
    out = {}
    prefix = f"{ROOT}/shop/migrations/"
    for path in sorted(p for p in state.vfs if p.startswith(prefix)):
        m = re.match(r"(\d{4}_\w+)\.py$", path[len(prefix):])
        fields = re.search(r"fields\s*=\s*(\[[^\]]*\])", state.read_file(path) or "") if m else None
        if m:
            try:
                out[m.group(1)] = list(ast.literal_eval(fields.group(1))) if fields else []
            except (ValueError, SyntaxError):
                out[m.group(1)] = []
    return out


def _unapplied_fields(state) -> list[str]:
    applied = data(state)["applied"]
    columns = {f for name, fields in _migrations(state).items() if name in applied for f in fields}
    return [f for f in _model_fields(state) if f not in columns]


def cmd_manage(shell, args: list[str], have: set) -> CmdOut:
    state = shell.state
    if "django" not in have:
        return fail("ImportError: Couldn't import Django.", 1)
    sub = args[0] if args else "help"
    migrations = _migrations(state)
    applied = data(state)["applied"]
    pending = [f for f in _model_fields(state) if f not in {x for v in migrations.values() for x in v}]
    if sub == "showmigrations":
        return ok("shop\n" + "\n".join(f" [{'X' if n in applied else ' '}] {n}" for n in migrations))
    if sub == "makemigrations":
        if "--check" in args:
            return CmdOut("" if not pending else "Migrations for 'shop' are missing", 1 if pending else 0)
        if not pending:
            return ok("No changes detected")
        name = f"{len(migrations) + 1:04d}_order_{'_'.join(pending)}"
        state.write_file(f"{ROOT}/shop/migrations/{name}.py", f"# Generated by Django 5.0.6\nfields = {json.dumps(pending)}\n")
        adds = "\n".join(f"    - Add field {f} to order" for f in pending)
        return ok(f"Migrations for 'shop':\n  shop/migrations/{name}.py\n{adds}")
    if sub == "migrate":
        todo = [n for n in migrations if n not in applied]
        applied.update(todo)
        body = "\n".join(f"  Applying shop.{n}... OK" for n in todo) or "  No migrations to apply."
        if pending:
            body += "\n  Your models in app(s): 'shop' have changes that are not yet reflected in a migration."
        return ok("Operations to perform:\n  Apply all migrations: shop\nRunning migrations:\n" + body)
    if sub == "check":
        return ok("System check identified no issues (0 silenced).")
    if sub == "help":
        return ok("Available subcommands:\n    check\n    makemigrations\n    migrate\n    showmigrations")
    return fail(f"Unknown command: '{sub}'", 1)


# --------------------------------------------------------------------------- terminal hook
def install(shell, slug: str) -> None:
    if getattr(shell, "_py_installed", False):
        return
    shell._py_installed = True
    seed(shell.state, slug)
    data(shell.state)["slug"] = slug

    def handler(parts: list[str], line: str):
        if not parts:
            return None
        state = shell.state
        name = parts[0].rsplit("/", 1)[-1]
        if parts[0] in ("source", ".") and len(parts) == 2 and parts[1].endswith("activate"):
            path = state.resolve_path(parts[1])
            if state.read_file(path) is None:
                return fail(f"bash: {parts[1]}: No such file or directory", 1)
            state.env["VIRTUAL_ENV"] = path.rsplit("/bin/", 1)[0]
            return ok("")
        if parts[0] == "deactivate":
            state.env.pop("VIRTUAL_ENV", None)
            return ok("")
        if re.fullmatch(r"python(3(\.\d+)?)?", name):
            return cmd_python(shell, parts[1:], _venv_of(state, parts[0]))
        if re.fullmatch(r"pip3?", name):
            return cmd_pip(shell, parts[1:], _venv_of(state, parts[0]))
        if name == "flask":
            return cmd_flask(shell, parts[1:], _venv_of(state, parts[0]))
        if name == "curl":
            return cmd_curl(shell, parts[1:])
        return None

    shell._extra_handlers.insert(0, handler)


# --------------------------------------------------------------------------- grading
_CHECKS = {
    "sim-python-syntax-error": "import main\nassert main.total([1, 2, 4]) == 7, 'total() no longer adds the prices'\n"
                               "runpy.run_path('main.py', run_name='__main__')\n",
    "sim-python-pip-missing": "runpy.run_path('main.py', run_name='__main__')\n",
    "sim-python-env-missing": "runpy.run_path('main.py', run_name='__main__')\n",
    "sim-python-circular-import": "import billing\nassert billing.tax_for(50) == 10.0, 'billing.tax_for() is wrong'\n"
                                  "import orders\nassert orders.order_total(10) == 12.0, 'orders.order_total() is wrong'\n"
                                  "runpy.run_path('main.py', run_name='__main__')\n",
    "sim-python-flask-500": "import app as m\nc = m.app.test_client()\n"
                            "for i, who in ((1, 'asha'), (2, 'ravi')):\n    r = c.get('/users/%d' % i)\n"
                            "    assert r.status_code == 200 and who in r.text, '/users/%d answers %d' % (i, r.status_code)\n"
                            "for i in (3, 99):\n    s = c.get('/users/%d' % i).status_code\n"
                            "    assert s == 404, 'an unknown user id answers %d, not 404' % s\n",
    "sim-python-memory-leak": "import tracemalloc\nimport app\n"
                              "assert app.handle(7) == 'ok 7', 'handle() no longer returns ok <id>'\ntracemalloc.start()\n"
                              "for i in range(500):\n    app.handle(i)\nfirst = tracemalloc.get_traced_memory()[0]\n"
                              "for i in range(500, 3500):\n    assert app.handle(i) == 'ok %d' % i\n"
                              "grew = tracemalloc.get_traced_memory()[0] - first\n"
                              "assert grew < 2_000_000, 'memory still grows: %d KiB over 3000 requests' % (grew // 1024)\n",
    "sim-python-venv-broken": "runpy.run_path('main.py', run_name='__main__')\n",
}


def _imports(source: str) -> set[str]:
    tree = ast.parse(source)
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _reads_env(source: str, name: str) -> bool:
    """Whether the code reads os.environ[name], os.environ.get(name) or os.getenv(name); comments do not count."""
    def environ(node) -> bool:
        return getattr(node, "attr", getattr(node, "id", "")) == "environ"

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Subscript) and environ(node.value) and getattr(node.slice, "value", None) == name:
            return True
        if isinstance(node, ast.Call) and node.args and getattr(node.args[0], "value", None) == name:
            func = node.func
            called = getattr(func, "attr", getattr(func, "id", ""))
            if called == "getenv" or (called in ("get", "pop") and environ(getattr(func, "value", None))):
                return True
    return False


def _verify(state, slug: str, packages: set, env: dict) -> str:
    """Run the lab's check against the project; returns "" or what is still wrong."""
    token = secrets.token_hex(16)
    body = "".join("    " + line + "\n" for line in _CHECKS[slug].splitlines())
    driver = f"try:\n{body}    print({token!r})\nexcept BaseException as exc:\n" \
             "    print('WHY ' + type(exc).__name__ + ': ' + str(exc)[:200])\n"
    rc, out, err, timed_out = run_python(project_files(state, ROOT), driver, packages, env, timeout=20)
    if token in out.splitlines():
        return ""
    if timed_out:
        return "the program did not finish in time"
    why = next((ln[4:] for ln in out.splitlines() if ln.startswith("WHY ")), "")
    return why or (err.strip().splitlines() or ["the program did not finish"])[-1]


def grade(state, slug: str) -> tuple[bool, str]:
    seed(state, slug)
    if slug not in _NO_EXECUTION and not can_run_python():
        return False, NO_SANDBOX
    d = data(state)
    packages, env = set(d["packages"]), {}
    if slug == "sim-python-django-migration":
        if "status" not in _model_fields(state):
            return False, "shop/models.py no longer defines Order.status; keep the model and migrate the database"
        missing = _unapplied_fields(state)
        return (False, f"the database is still missing column(s): {', '.join(missing)}") if missing else (True, "Lab validation passed")
    if slug == "create-flask-app-do":
        if "flask" not in packages and not any("flask" in v for v in d["venvs"].values()):
            return False, "flask is not installed"
        server = d.get("server")
        if not server:
            return False, "no Flask server is running (flask --app <file> run, or python3 <file>)"
        token = secrets.token_hex(16)
        driver = (f"import {server['module']}\nimport flask\napp = flask.Flask.instances[-1]\n"
                  "good = [r for r, m, f in app.routes if 'GET' in m and '<' not in r "
                  "and app.test_client().get(r).status_code < 300]\n"
                  f"print({token!r}) if good else None\n")
        _rc, out, _err, _t = run_python(project_files(state, ROOT), driver, server["packages"])
        if token in out.splitlines():
            return True, "Lab validation passed"
        return False, "the app has no route that answers with a 2xx response"
    if slug == "sim-python-env-missing":
        value = state.env.get("APP_API_KEY") or next(
            (ln.split("=", 1)[1].strip().strip("\"'") for ln in (state.read_file("/etc/environment") or "").splitlines()
             if ln.startswith("APP_API_KEY=")), "")
        if not value:
            return False, "APP_API_KEY is not set in the service's environment"
        if value != LABS[slug]["extra"]["/etc/app/api.key"].strip():
            return False, "APP_API_KEY is set, but not to the key in /etc/app/api.key"
        try:
            if not _reads_env(state.read_file(f"{ROOT}/main.py") or "", "APP_API_KEY"):
                return False, "main.py must still read APP_API_KEY from the environment"
        except SyntaxError:
            return False, "main.py does not parse"
        env["APP_API_KEY"] = value
    if slug == "sim-python-pip-missing":
        if "requests" not in packages:
            return False, "requests is not installed"
        try:
            if "requests" not in _imports(state.read_file(f"{ROOT}/main.py") or ""):
                return False, "main.py must still use the requests package"
        except SyntaxError:
            return False, "main.py does not parse"
    if slug == "sim-python-circular-import":
        try:
            graph = {n: _imports(state.read_file(f"{ROOT}/{n}.py") or "") for n in ("orders", "billing")}
        except SyntaxError as exc:
            return False, f"syntax error: {exc.msg}"
        if "billing" in graph["orders"] and "orders" in graph["billing"]:
            return False, "orders.py and billing.py still import each other at module level"
    if slug == "sim-python-venv-broken":
        venv = f"{ROOT}/.venv"
        if _venv_problem(state, venv):
            return False, ".venv is still broken: recreate it with python3 -m venv .venv"
        packages = set(d["venvs"].get(venv, set()))
        if "requests" not in packages:
            return False, "requirements.txt is not installed in .venv"
    why = _verify(state, slug, packages, env)
    return (False, why) if why else (True, "Lab validation passed")
