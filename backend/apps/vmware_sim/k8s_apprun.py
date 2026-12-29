"""Run the Python web application a learner built into an image, one request at a time, in the coding sandbox.

Nothing of the learner's runs in this process. The program goes to `apps.labs.code_exec._execute`, the backend that
grades coding labs (a throwaway container on the server; the system or WebAssembly sandbox on the desktop), and it is
refused where that backend is refused. The sandbox has no network, so inside it:

* `http.server` (and `wsgiref`) servers are handed the request directly instead of listening on a socket;
* `urllib.request.urlopen` reaches only the simulated model server pods the calling pod could reach in the cluster.

Each request starts the program afresh, so nothing kept in memory survives between requests.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
from collections import OrderedDict

from . import k8s_model as M
from . import k8s_noderun
from . import k8s_simllm

TIMEOUT_SECONDS = 8
MAX_LOG_LINES = 200
_MARK = "__FIXITLAB_APP__:"
_CACHE: "OrderedDict[str, dict]" = OrderedDict()
_LOCK = threading.Lock()

_GUEST = r'''
import io, json, os, runpy, socketserver, sys, traceback
import urllib.error, urllib.request

_OUT = sys.stdout
_SPEC = json.loads(__SPEC__)
exec(compile(__MODEL__, "<simulated model>", "exec"), globals())
for _path, _text in _SPEC["files"].items():
    os.makedirs(os.path.dirname(_path) or ".", exist_ok=True)
    with open(_path, "w", encoding="utf-8") as _fh:
        _fh.write(_text)
os.environ.update(_SPEC["env"])
sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.dirname(os.path.abspath(_SPEC["script"])))
sys.argv = [_SPEC["script"]] + _SPEC["args"]
_LOG = io.StringIO()
sys.stdout = sys.stderr = _LOG
_RESULT = {"served": False, "responses": [], "calls": [], "startup": "", "error": False, "exit": 0, "port": 0, "host": ""}


class _Done(BaseException):
    pass


class _Need(BaseException):
    """A call to another application: the cluster has to run that one first, then this program is run again."""


class _Sock:
    def __init__(self, data):
        self.data, self.out = data, io.BytesIO()

    def makefile(self, mode="r", *args, **kwargs):
        return io.BytesIO(self.data) if "r" in mode else self

    def sendall(self, data):
        if self.out.tell() < 400000:
            self.out.write(bytes(data))

    write = sendall

    def flush(self):
        pass

    def close(self):
        pass

    def settimeout(self, value):
        pass

    def setsockopt(self, *args):
        pass

    def fileno(self):
        return -1


def _parse(raw):
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    parts = lines[0].split(" ")
    headers = {}
    for line in lines[1:]:
        key, _, value = line.partition(":")
        headers[key.strip().lower()] = value.strip()
    if len(parts) < 2 or not parts[1].isdigit():
        return {"status": 0, "content_type": "", "body": ""}
    return {"status": int(parts[1]), "content_type": headers.get("content-type", "").split(";")[0],
            "body": body[:200000].decode("utf-8", "replace")}


def _serve(server, *args, **kwargs):
    _RESULT["served"] = True
    _RESULT["startup"] = _LOG.getvalue()
    _LOG.seek(0)
    _LOG.truncate()
    host, port = server.server_address[0], server.server_address[1]
    _RESULT["host"], _RESULT["port"] = str(host), int(port)
    if hasattr(server, "setup_environ"):
        server.setup_environ()
    for req in _SPEC["requests"]:
        body = req.get("body", "").encode("utf-8")
        head = "%s %s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\nContent-Length: %d\r\n" % (
            req["method"], req["path"], req.get("host", "app"), len(body))
        if body:
            head += "Content-Type: %s\r\n" % req.get("content_type", "application/x-www-form-urlencoded")
        for _name, _value in (req.get("headers") or {}).items():
            if _name.lower() not in ("host", "content-length", "content-type", "connection"):
                head += "%s: %s\r\n" % (_name, str(_value).replace("\r", "").replace("\n", ""))
        sock = _Sock(head.encode("latin-1", "replace") + b"\r\n" + body)
        try:
            server.RequestHandlerClass(sock, ("10.244.0.1", 40000), server)
        except Exception:
            traceback.print_exc(limit=6)
        _RESULT["responses"].append(_parse(sock.out.getvalue()))
    raise _Done()


def _tcp_init(self, server_address, RequestHandlerClass, bind_and_activate=True):
    self.server_address = tuple(server_address)
    self.RequestHandlerClass = RequestHandlerClass
    self.server_name, self.server_port = "app", server_address[1]
    self.socket = None


class _Reply(io.BytesIO):
    def __init__(self, status, data, url):
        io.BytesIO.__init__(self, data)
        self.status = self.code = status
        self.url = url
        self.headers = {"Content-Type": "application/json"}

    def getcode(self):
        return self.status


def _urlopen(url, data=None, timeout=None, **kwargs):
    method, sent = None, {}
    if isinstance(url, urllib.request.Request):
        data = url.data if data is None else data
        sent = {k.lower(): v for k, v in list(url.headers.items()) + list(url.unredirected_hdrs.items())}
        method, url = url.get_method(), url.full_url
    method = method or ("POST" if data is not None else "GET")
    rest = url.split("://", 1)[-1]
    netloc, _, path = rest.partition("/")
    netloc = netloc if ":" in netloc else netloc + ":80"
    full, path = "/" + path, "/" + path.split("?")[0]
    target = _SPEC["backends"].get(netloc)
    if target is None:
        raise urllib.error.URLError("[Errno -2] Name or service not known: %s" % netloc)
    if target.get("error"):
        raise urllib.error.URLError(target["error"])
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else (data or "")
    if target.get("app"):
        key = json.dumps([netloc, method, full, text, sorted(sent.items())])
        got = _SPEC.get("replies", {}).get(key)
        if got is None:
            _RESULT["need"] = {"key": key, "netloc": netloc, "method": method, "path": full, "body": text, "headers": sent}
            raise _Need()
        if got.get("error"):
            raise urllib.error.URLError(got["error"])
        status, payload = got["status"], got["body"].encode("utf-8")
    else:
        if "vectordb" in target:
            status, answer = vector_api(target["vectordb"], method, path, text)
        elif path == "/v1/chat/completions" and method == "POST":
            status, answer = completion(text, target.get("serves", ""))
        elif path in ("/healthz", "/health"):
            status, answer = 200, {"status": "ok"}
        elif path == "/v1/models":
            status, answer = 200, {"data": [{"id": target.get("model", "sim-llm")}]}
        else:
            status, answer = 404, {"error": {"message": "no such route: " + path}}
        payload = json.dumps(answer).encode("utf-8")
    _RESULT["calls"].append({"backend": netloc, "line": "%s %s %d" % (method, path, status),
                             "traceparent": sent.get("traceparent", "")})
    if status >= 400:
        raise urllib.error.HTTPError(url, status, payload.decode("utf-8", "replace"), {}, io.BytesIO(payload))
    return _Reply(status, payload, url)


socketserver.TCPServer.__init__ = _tcp_init
socketserver.TCPServer.server_close = lambda self: None
socketserver.BaseServer.serve_forever = _serve
socketserver.BaseServer.handle_request = _serve
socketserver.BaseServer.shutdown = lambda self: None
urllib.request.urlopen = _urlopen

try:
    runpy.run_path(_SPEC["script"], run_name="__main__")
except (_Done, _Need):
    pass
except SystemExit as exc:
    _RESULT["exit"] = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
except BaseException:
    _kind, _value, _trace = sys.exc_info()
    while _trace and _trace.tb_frame.f_code.co_filename in (__file__, "<frozen runpy>") or (
            _trace and "runpy" in _trace.tb_frame.f_code.co_filename):
        _trace = _trace.tb_next
    traceback.print_exception(_kind, _value, _trace, limit=8)
    _RESULT["error"], _RESULT["exit"] = True, 1
_RESULT["log"] = _LOG.getvalue()[-20000:]
_RESULT["startup"] = _RESULT["startup"][-8000:]
_OUT.write("\n__MARK__" + json.dumps(_RESULT) + "\n")
'''


def _outage(message: str) -> dict:
    return {"ran": False, "why": message}


def _execute(spec: dict) -> dict:
    from apps.labs import code_exec
    from common import learner_sandbox

    refused = learner_sandbox.refusal("python")
    if refused:
        return _outage(refused)
    # The learner's files go in last, so that nothing inside them is taken for a placeholder.
    source = (_GUEST.replace("__MARK__", _MARK)
              .replace("__MODEL__", repr(k8s_simllm.SOURCE))
              .replace("__SPEC__", repr(json.dumps(spec))))
    workdir = tempfile.mkdtemp(prefix="fixitlab_app_")
    try:
        script = os.path.join(workdir, "main.py")
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(source)
        try:
            rc, stdout, stderr, timed_out = code_exec._execute(  # noqa: SLF001 - the one learner-code backend
                "python", source, "main.py", [sys.executable, "-I", "-B", script], workdir, TIMEOUT_SECONDS,
                limit_address_space=True)
        except code_exec.InProcessExecutionForbidden:
            return _outage("the sandbox that runs application code is unavailable")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    if timed_out:
        return {"ran": True, "served": False, "responses": [], "calls": [], "error": True, "exit": 137, "port": 0, "host": "",
                "startup": "", "log": f"(the program was stopped after {TIMEOUT_SECONDS} seconds: a request handler or the "
                                      "start-up code did not return)"}
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(_MARK):
            try:
                return {"ran": True, **json.loads(line[len(_MARK):])}
            except ValueError:
                break
    tail = (stderr or "").strip().splitlines()[-1:] or [f"exit code {rc}"]
    return _outage("the program could not be run: " + tail[0][:300])


def run(files: dict, script: str, args: list[str], env: dict, requests: list[dict], backends: dict, *, cache: bool = True,
        replies: dict | None = None) -> dict:
    spec = {"files": files, "script": script, "args": args, "env": env, "requests": requests, "backends": backends,
            "replies": replies or {}}
    key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode("utf-8", "replace")).hexdigest()
    if cache:
        with _LOCK:
            if key in _CACHE:
                _CACHE.move_to_end(key)
                return _CACHE[key]
    result = k8s_noderun.execute(spec) if script.endswith(k8s_noderun.SUFFIXES) else _execute(spec)
    if result["ran"]:  # an outage is never remembered
        with _LOCK:
            _CACHE[key] = result
            while len(_CACHE) > 128:
                _CACHE.popitem(last=False)
    return result


# --------------------------------------------------------------------------- what the cluster model asks

def content_of(state: dict, pod: dict, defn: dict) -> dict | None:
    """The files of the Python application this pod was started from, or None for any other image."""
    if not defn.get("digest"):
        return None
    contents = state.get("image_content") or {}
    pinned = next((d for d in (pod["metadata"].get("_digests") or {}).values() if d in contents), defn["digest"])
    content = contents.get(pinned) or {}
    return content if content.get("kind") == "code" and content.get("script") else None


def _env(state: dict, pod: dict) -> dict[str, str]:
    from . import k8s_ctl as C
    env: dict[str, str] = {}
    C._env_value(state, M.ns_of(pod), pod["spec"]["containers"][0], env)
    return {"HOSTNAME": M.name_of(pod), **{str(k): str(v) for k, v in env.items()}}


def backends_for(state: dict, pod: dict) -> dict:
    """Every address under which `pod` could call a model server, a vector database or another application, with the
    cluster's own refusal if it cannot."""
    from . import k8s_aiwork
    from . import k8s_ctl as C
    from . import k8s_net as N
    out: dict = {}
    ns = M.ns_of(pod)
    outer = state.pop("_request", None)  # the probes below are not part of the request being served
    was_probing = state.get("_probe")
    state["_probe"] = True  # reachability only: the program at the other end is not run
    for svc in M.listing(state, "Service"):
        kind, target_pod = "", None
        for e in C.service_endpoints(state, svc):
            target = e.get("pod")
            if target is None:
                continue
            defn = N._image_def(state, target)
            if defn.get("workload") in ("serve", "vectordb"):
                kind, target_pod = defn["workload"], target
                break
            if content_of(state, target, defn) is not None:
                kind, target_pod = "app", target
                break
        if target_pod is None:
            continue
        name, svc_ns = M.name_of(svc), M.ns_of(svc)
        names = [f"{name}.{svc_ns}", f"{name}.{svc_ns}.svc", f"{name}.{svc_ns}.svc.cluster.local"]
        if svc_ns == ns:
            names.append(name)
        if svc["spec"].get("clusterIP") not in (None, "None"):
            names.append(svc["spec"]["clusterIP"])
        where = [M.ns_of(target_pod), M.name_of(target_pod)]
        if kind == "serve":
            info = k8s_aiwork.served(state, target_pod)
            entry = {"model": info["model"], "serves": info["model"], "pod": where}
        elif kind == "vectordb":
            entry = {"vectordb": k8s_aiwork.collections(state, target_pod), "pod": where}
        else:
            entry = {"app": True, "pod": where}
        for port in svc["spec"].get("ports") or []:
            number = int(port.get("port", 0))
            for host in names:
                res = N.http_request(state, pod, f"http://{host}:{number}/healthz")
                out[f"{host}:{number}"] = entry if res["ok"] else {"error": res["error"]}
    if was_probing:
        state["_probe"] = was_probing
    else:
        state.pop("_probe", None)
    if outer is not None:
        state["_request"] = outer
    return out


def _lines(text: str) -> list[str]:
    return [line for line in str(text or "").splitlines() if line.strip()][-MAX_LOG_LINES:]


def add_log(pod: dict, lines: list[str]) -> None:
    if lines:
        pod["_reqlog"] = (pod.get("_reqlog", []) + lines)[-MAX_LOG_LINES:]


MAX_HOPS = 4   # how deep applications may call each other
MAX_CALLS = 6  # calls to other applications while serving one request


def _launch(state: dict, pod: dict, content: dict, requests: list[dict], *, cache: bool) -> tuple[dict, dict]:
    """Run the program. A call to another application is served by that application, then this one is run again with
    the answer: every request starts the program afresh, so the replay is the same execution."""
    from . import k8s_net as N
    backends = backends_for(state, pod)
    replies: dict = {}
    while True:
        result = run(content["files"], content["script"], content.get("args") or [], _env(state, pod), requests, backends,
                     cache=cache, replies=replies)
        need = result.get("need")
        if not need or not result["ran"]:
            return result, backends
        depth = int(state.get("_depth", 0))
        if depth >= MAX_HOPS or len(replies) >= MAX_CALLS:
            replies[need["key"]] = {"error": "too many chained calls between services (is there a loop?)"}
            continue
        outer = state.pop("_request", None)
        state["_depth"] = depth + 1
        state["_request"] = {"query": need["path"].partition("?")[2], "body": need["body"], "method": need["method"],
                             "headers": need["headers"], "content_type": need["headers"].get("content-type", ""),
                             "log": bool((outer or {}).get("log"))}
        try:
            res = N.http_request(state, pod, f"http://{need['netloc']}{need['path']}", need["headers"])
        finally:
            state.pop("_request", None)
            state.pop("_depth", None)
            if depth:
                state["_depth"] = depth
            if outer is not None:
                state["_request"] = outer
        replies[need["key"]] = ({"status": res["status"], "body": res["body"]} if res["ok"] else {"error": res["error"]})


def start(state: dict, pod: dict, c: dict, content: dict, port: int) -> tuple[dict | None, list[str], dict]:
    """Start the program as the kubelet would: (failed exit or None, its log, {probe path: status})."""
    paths = []
    for probe in ("startupProbe", "livenessProbe", "readinessProbe"):
        path = ((c.get(probe) or {}).get("httpGet") or {}).get("path")
        if path and path not in paths:
            paths.append(path)
    result, _ = _launch(state, pod, content, [{"method": "GET", "path": p} for p in paths], cache=True)
    if not result["ran"]:
        return {"code": 1, "reason": "Error", "message": ""}, [result["why"]], {}
    log = _lines(result["startup"]) + _lines(result["log"])
    if not result["served"]:
        reason = "Completed" if result["exit"] == 0 else "Error"
        return {"code": result["exit"], "reason": reason, "message": ""}, log, {}
    if result["host"] in ("127.0.0.1", "localhost"):
        log.append(f"(the server listens on {result['host']} only: nothing outside the container can reach it)")
    elif port and result["port"] != port:
        log.append(f"(the server listens on port {result['port']}, but the image exposes {port})")
    endpoints = {p: r["status"] for p, r in zip(paths, result["responses"])}
    return None, log, endpoints


def respond(state: dict, pod: dict, content: dict, port: int, path: str, method: str) -> dict:
    """One HTTP request to the program in `pod`, in the shape `k8s_net` returns."""
    from . import k8s_aiwork
    from . import k8s_net as N
    if state.get("_probe"):
        return N._result(True, status=200, body="")
    extra = state.get("_request") or {}
    method = extra.get("method") or method
    full = path + ("?" + extra["query"] if extra.get("query") and "?" not in path else "")
    request = {"method": method, "path": full.replace(" ", "%20")[:4000], "body": str(extra.get("body") or "")[:65536],
               "content_type": extra.get("content_type") or "application/x-www-form-urlencoded"}
    logged = bool(extra.get("log"))
    env = _env(state, pod)
    headers = {str(k).lower(): str(v) for k, v in (extra.get("headers") or {}).items()}
    trace = k8s_aiwork.start_span(state, pod, env, headers, logged)
    if trace:
        headers["traceparent"] = trace["traceparent"]
    request["headers"] = headers
    result, backends = _launch(state, pod, content, [request], cache=not logged)
    if not result["ran"]:
        return N._result(True, status=503, body=result["why"])
    if trace:
        k8s_aiwork.finish_span(state, trace, f"{method} {path}", result, backends)
    if logged:
        add_log(pod, _lines(result["log"]))
        for call in result["calls"]:
            entry = backends.get(call["backend"]) or {}
            if entry.get("app"):
                continue  # that application logged the request itself
            ns, name = entry["pod"]
            server = M.get(state, "Pod", ns, name)
            if server is not None:
                add_log(server, [call["line"]])
    name = M.name_of(pod)
    if not result["served"] or result["host"] in ("127.0.0.1", "localhost") or (port and result["port"] != port):
        return N._result(False, err=f"Failed to connect to {name} port {port} after 3 ms: Couldn't connect to server", errno=7,
                         trace=[f"{name}: nothing is listening on 0.0.0.0:{port}"])
    answer = result["responses"][0]
    if not answer["status"]:
        return N._result(False, err="Empty reply from server", errno=52, trace=[f"{name} closed the connection: see kubectl logs"])
    out = N._result(True, status=answer["status"], body="" if method == "HEAD" else answer["body"])
    out["content_type"] = answer["content_type"]
    return out
