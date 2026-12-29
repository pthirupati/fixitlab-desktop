"""Run a learner's Node.js web application, one request at a time, in the coding sandbox.

The program runs on whatever the coding labs use for JavaScript: Node in the server's container, or QuickJS in the
WebAssembly sandbox on the desktop. Neither has a network here, so `require` is replaced: `http.createServer` receives
the request directly, `fetch` reaches only the simulated model servers and services the calling pod could reach, and
timers run at once. Only the built-in modules listed in `_GUEST` exist: there is no npm registry.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile

SUFFIXES = (".js", ".cjs")
TIMEOUT_SECONDS = 8
_MARK = "__FIXITLAB_APP__:"

_GUEST = r'''
(async function () {
  "use strict";
  const SPEC = JSON.parse(__SPEC__);
  const out = console.log.bind(console);
  const log = [];
  const show = (v) => (typeof v === "string" ? v : v instanceof Error ? v.name + ": " + v.message : JSON.stringify(v));
  const record = (...a) => { if (log.length < 400) log.push(a.map(show).join(" ")); };
  const say = { log: record, info: record, warn: record, error: record, debug: record, trace: record };
  const result = { served: false, responses: [], calls: [], startup: "", log: "", error: false, exit: 0, port: 0, host: "" };
  const env = Object.assign({ NODE_ENV: "production" }, SPEC.env);
  const Exit = function (code) { this.code = code; };
  const timers = [];
  const fakeProcess = {
    env, argv: ["node", SPEC.script].concat(SPEC.args), exit: (c) => { throw new Exit(c || 0); }, on: () => fakeProcess,
    stdout: { write: (s) => { record(String(s).replace(/\n$/, "")); return true; } }, version: "v22.0.0", uptime: () => 1,
  };
  fakeProcess.stderr = fakeProcess.stdout;
  const later = (fn, ms, ...a) => { timers.push(() => fn(...a)); return timers.length; };

  function emitter(obj) {
    const handlers = {};
    obj.on = (name, fn) => { (handlers[name] = handlers[name] || []).push(fn); return obj; };
    obj.once = obj.on;
    obj.emit = (name, ...a) => { (handlers[name] || []).forEach((fn) => fn(...a)); return !!handlers[name]; };
    return obj;
  }

  let server = null;
  const http = {
    STATUS_CODES: { 200: "OK", 201: "Created", 400: "Bad Request", 404: "Not Found", 500: "Internal Server Error" },
    createServer(options, handler) {
      const h = typeof options === "function" ? options : handler;
      const s = emitter({ handler: h });
      s.listen = (port, host, cb) => {
        server = s;
        result.served = true;
        result.port = Number(port) || 0;
        result.host = typeof host === "string" ? host : "0.0.0.0";
        const done = typeof host === "function" ? host : cb;
        if (done) later(done, 0);
        return s;
      };
      s.close = () => s;
      if (s.handler) s.on("request", s.handler);
      return s;
    },
  };

  const params = (query) => {
    const pairs = [];
    for (const part of String(query || "").replace(/^\?/, "").split("&")) {
      if (!part) continue;
      const i = part.indexOf("=");
      const dec = (x) => { try { return decodeURIComponent(x.replace(/\+/g, " ")); } catch (e) { return x; } };
      pairs.push([dec(i < 0 ? part : part.slice(0, i)), dec(i < 0 ? "" : part.slice(i + 1))]);
    }
    return pairs;
  };
  class Params {
    constructor(query) { this.pairs = typeof query === "string" ? params(query) : Object.entries(query || {}); }
    get(k) { const p = this.pairs.find((x) => x[0] === k); return p ? p[1] : null; }
    getAll(k) { return this.pairs.filter((x) => x[0] === k).map((x) => x[1]); }
    has(k) { return this.pairs.some((x) => x[0] === k); }
    set(k, v) { this.pairs = this.pairs.filter((x) => x[0] !== k).concat([[k, String(v)]]); }
    toString() { return this.pairs.map(([k, v]) => encodeURIComponent(k) + "=" + encodeURIComponent(v)).join("&"); }
  }
  class Url {
    constructor(input, base) {
      let text = String(input);
      if (!/^[a-z]+:\/\//i.test(text)) text = String(base || "http://localhost").replace(/\/$/, "") + (text.startsWith("/") ? "" : "/") + text;
      const m = text.match(/^([a-z]+:)\/\/([^\/?#]*)([^?#]*)(\?[^#]*)?/i);
      if (!m) throw new TypeError("Invalid URL: " + input);
      this.protocol = m[1]; this.host = m[2]; this.hostname = m[2].split(":")[0]; this.port = m[2].split(":")[1] || "";
      this.pathname = m[3] || "/"; this.search = m[4] || ""; this.searchParams = new Params(this.search); this.href = text;
    }
    toString() { return this.href; }
  }
  const urlModule = {
    URL: Url, URLSearchParams: Params,
    parse(text, withQuery) {
      const u = new Url(text);
      const query = Object.fromEntries(u.searchParams.pairs);
      return { pathname: u.pathname, search: u.search, query: withQuery ? query : u.search.slice(1), path: u.pathname + u.search };
    },
  };

  class Need {}
  async function fetch(input, init) {
    init = init || {};
    const u = new Url(String(input));
    const netloc = u.hostname + ":" + (u.port || "80");
    const method = String(init.method || "GET").toUpperCase();
    const body = init.body ? String(init.body) : "";
    const headers = {};
    for (const [k, v] of Object.entries(init.headers || {})) headers[k.toLowerCase()] = String(v);
    const target = SPEC.backends[netloc];
    if (!target) throw new TypeError("fetch failed: getaddrinfo ENOTFOUND " + u.hostname);
    if (target.error) throw new TypeError("fetch failed: " + target.error);
    let status, text;
    if (target.app) {
      const key = JSON.stringify([netloc, method, u.pathname + u.search, body, Object.entries(headers).sort()]);
      const got = SPEC.replies[key];
      if (!got) {
        result.need = { key, netloc, method, path: u.pathname + u.search, body, headers };
        throw new Need();
      }
      if (got.error) throw new TypeError("fetch failed: " + got.error);
      status = got.status; text = got.body;
    } else {
      const answer = SPEC.answers[netloc + " " + u.pathname];
      if (answer) { status = 200; text = answer; } else { status = 404; text = JSON.stringify({ error: "no such route: " + u.pathname }); }
    }
    result.calls.push({ backend: netloc, line: method + " " + u.pathname + " " + status, traceparent: headers.traceparent || "" });
    return { ok: status >= 200 && status < 300, status, text: async () => text, json: async () => JSON.parse(text) };
  }

  const files = SPEC.files;
  const cache = {};
  const builtin = {
    http, url: urlModule, querystring: {
      parse: (q) => Object.fromEntries(params(q)),
      stringify: (o) => new Params(o).toString(),
    },
    fs: {
      readFileSync(name) {
        const key = String(name).replace(/^\.\//, "").replace(/^\/app\//, "");
        if (!(key in files)) throw new Error("ENOENT: no such file or directory, open '" + name + "'");
        return files[key];
      },
      existsSync: (name) => String(name).replace(/^\.\//, "").replace(/^\/app\//, "") in files,
    },
  };
  function load(name) {
    const module = { exports: {} };
    cache[name] = module;
    const fn = new Function("require", "module", "exports", "process", "console", "fetch", "setTimeout", "setInterval",
                            "setImmediate", "URL", "URLSearchParams", "__dirname", files[name].replace(/^#!.*/, ""));
    fn(require, module, module.exports, fakeProcess, say, fetch, later, () => 0, later, Url, Params, "/app");
    return module.exports;
  }
  function require(name) {
    const short = String(name).replace(/^node:/, "");
    if (builtin[short]) return builtin[short];
    if (short.startsWith(".")) {
      const base = short.replace(/^\.\//, "");
      for (const candidate of [base, base + ".js", base + ".json", base + "/index.js"]) {
        if (!(candidate in files)) continue;
        if (candidate.endsWith(".json")) return JSON.parse(files[candidate]);
        return cache[candidate] ? cache[candidate].exports : load(candidate);
      }
    }
    const err = new Error("Cannot find module '" + name + "' (this sandbox has http, url, querystring and fs; there is no npm registry)");
    err.code = "MODULE_NOT_FOUND";
    throw err;
  }

  let failed = null;
  async function drain(finished) {
    for (let i = 0; i < 2000 && !finished(); i++) {
      await null;
      while (timers.length) { try { timers.shift()(); } catch (e) { failed = e; } }
      if (result.need || failed) return;
    }
  }
  const describe = (e) => (e && e.stack ? e.name + ": " + e.message : show(e));

  try {
    load(SPEC.script);
    await drain(() => false);
    if (failed) throw failed;
  } catch (e) {
    if (e instanceof Exit) result.exit = e.code;
    else if (!(e instanceof Need)) { record(describe(e)); result.error = true; result.exit = 1; }
  }
  result.startup = log.splice(0, log.length).join("\n").slice(-8000);

  if (result.served && !result.exit && server) {
    for (const req of SPEC.requests) {
      if (result.need) break;
      failed = null;
      const reply = { status: 0, content_type: "", body: "" };
      let ended = false;
      const headers = {};
      for (const [k, v] of Object.entries(req.headers || {})) headers[k.toLowerCase()] = v;
      if (req.body) headers["content-type"] = req.content_type || "application/x-www-form-urlencoded";
      headers.host = "app";
      const request = emitter({ method: req.method, url: req.path, headers, httpVersion: "1.1" });
      request.setEncoding = () => request;
      request[Symbol.asyncIterator] = async function* () { if (req.body) yield req.body; };
      const sent = {};
      let chunks = "";
      const response = emitter({ statusCode: 200, headersSent: false });
      response.setHeader = (k, v) => { sent[k.toLowerCase()] = v; return response; };
      response.getHeader = (k) => sent[k.toLowerCase()];
      response.writeHead = (status, a, b) => {
        response.statusCode = status;
        for (const [k, v] of Object.entries((typeof a === "object" ? a : b) || {})) response.setHeader(k, v);
        return response;
      };
      response.write = (c) => { chunks += String(c); return true; };
      response.end = (c) => {
        if (ended) return response;
        if (c !== undefined && typeof c !== "function") chunks += String(c);
        ended = true;
        reply.status = response.statusCode;
        reply.content_type = String(sent["content-type"] || "").split(";")[0];
        reply.body = chunks.slice(0, 200000);
        return response;
      };
      try {
        const pending = server.handler && server.handler(request, response);
        if (pending && pending.then) pending.then(null, (e) => { if (!(e instanceof Need)) failed = e; });
        later(() => { if (req.body) request.emit("data", req.body); request.emit("end"); }, 0);
        await drain(() => ended);
        if (failed) throw failed;
      } catch (e) {
        if (e instanceof Exit) { result.exit = e.code; result.error = true; }
        else if (!(e instanceof Need)) record("Uncaught " + describe(e));
      }
      result.responses.push(reply);
    }
  }
  result.log = log.join("\n").slice(-20000);
  out("\n__MARK__" + JSON.stringify(result));
})();
'''


def _answers(backends: dict) -> dict:
    """The GET routes of the simulated servers a Node program can call (it posts no model requests)."""
    out = {}
    for netloc, target in backends.items():
        if target.get("model"):
            out[f"{netloc} /healthz"] = out[f"{netloc} /health"] = '{"status": "ok"}'
            out[f"{netloc} /v1/models"] = json.dumps({"data": [{"id": target["model"]}]})
    return out


def execute(spec: dict) -> dict:
    """The same contract as `k8s_apprun._execute`, for a JavaScript entry point."""
    from apps.labs import code_exec
    from common import learner_sandbox

    refused = learner_sandbox.refusal("javascript")
    if refused:
        return {"ran": False, "why": refused}
    if not code_exec.language_runtime_available("javascript"):
        return {"ran": False, "why": "no JavaScript runtime is available on this computer"}
    payload = {**spec, "answers": _answers(spec["backends"])}
    # The learner's files go in last, so that nothing inside them is taken for a placeholder.
    source = _GUEST.replace("__MARK__", _MARK).replace("__SPEC__", json.dumps(json.dumps(payload)))
    workdir = tempfile.mkdtemp(prefix="fixitlab_app_")
    try:
        script = os.path.join(workdir, "main.js")
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(source)
        argv = [code_exec._node_binary() or "node", "--max-old-space-size=256", script]  # noqa: SLF001
        try:
            rc, stdout, stderr, timed_out = code_exec._execute(  # noqa: SLF001 - the one learner-code backend
                "javascript", source, "main.js", argv, workdir, TIMEOUT_SECONDS, limit_address_space=False)
        except code_exec.InProcessExecutionForbidden:
            return {"ran": False, "why": "the sandbox that runs application code is unavailable"}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    if timed_out:
        return {"ran": True, "served": False, "responses": [], "calls": [], "error": True, "exit": 137, "port": 0, "host": "",
                "startup": "", "log": f"(the program was stopped after {TIMEOUT_SECONDS} seconds)"}
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(_MARK):
            try:
                return {"ran": True, **json.loads(line[len(_MARK):])}
            except ValueError:
                break
    lines = [x for x in (stderr or "").strip().splitlines() if x.strip()]
    tail = next((x for x in lines if "Error" in x), lines[-1] if lines else f"exit code {rc}")
    # A program that does not parse never reaches the harness: that is the program's failure, not an outage.
    if "SyntaxError" in (stderr or ""):
        return {"ran": True, "served": False, "responses": [], "calls": [], "error": True, "exit": 1, "port": 0, "host": "",
                "startup": "", "log": tail[:300]}
    return {"ran": False, "why": "the program could not be run: " + tail[:300]}
