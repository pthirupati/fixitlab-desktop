"""Node labs outside the numbered academy series."""


def add(lab):
    lab("node-cluster-workers", "size the worker pool for cluster mode", """
Export startCluster(cluster, available, env): fork WEB_CONCURRENCY workers (a positive integer) or else `available` of them, and fork a
replacement when a worker exits with a non-zero code. Return the number started. `cluster` is an EventEmitter with fork().
""", """
function startCluster(cluster, available, env = process.env) {
  const wanted = Number(env.WEB_CONCURRENCY);
  const size = ⟦Number.isInteger(wanted) && wanted > 0 ? wanted : available¦available * 4⟧;
  cluster.on('exit', (worker, code) => {
    ⟦if (code !== 0) cluster.fork();⟧
  });
  for (let i = 0; i < size; i++) cluster.fork();
  return size;
}

module.exports = { startCluster };
""",
        ("sizes the pool", "const make = () => { const c = new events(); c.n = 0; c.fork = () => c.n++; return c; }; const a = make(); eq([m.startCluster(a, 4, {}), a.n], [4, 4]); const b = make(); eq([m.startCluster(b, 4, { WEB_CONCURRENCY: '2' }), b.n], [2, 2]); eq(m.startCluster(make(), 3, { WEB_CONCURRENCY: '0' }), 3); eq(m.startCluster(make(), require('os').availableParallelism(), { WEB_CONCURRENCY: 'x' }), 4);"),
        ("replaces crashed workers", "const c = new events(); c.n = 0; c.fork = () => c.n++; m.startCluster(c, 2, {}); c.emit('exit', {}, 1); eq(c.n, 3); c.emit('exit', {}, 0); eq(c.n, 3);"))

    lab("node-cors-blocked", "send CORS headers on actual requests from the SPA", """
Export createApp(origin): GET /api/items answers JSON [1,2]. The single page app at `origin` must be able to read it: both the OPTIONS
preflight (204) and the real response need Access-Control-Allow-Origin.
""", """
const http = require('http');

function createApp(origin) {
  return http.createServer((req, res) => {
    if (req.headers.origin === origin) {
      ⟦res.setHeader('Access-Control-Allow-Origin', origin);
      res.setHeader('Vary', 'Origin');⟧
    }
    if (req.method === 'OPTIONS') {
      if (req.headers.origin === origin) {
        res.setHeader('Access-Control-Allow-Origin', origin);
        res.setHeader('Access-Control-Allow-Methods', 'GET');
      }
      res.statusCode = 204;
      return res.end();
    }
    res.setHeader('Content-Type', 'application/json');
    res.end('[1,2]');
  });
}

module.exports = { createApp };
""",
        ("preflight and actual", "const app = m.createApp('https://app.test'); const o = { Origin: 'https://app.test' }; eq((await request(app, { method: 'OPTIONS', path: '/api/items', headers: o })).headers['access-control-allow-origin'], 'https://app.test'); const r = await request(app, { path: '/api/items', headers: o }); eq([r.headers['access-control-allow-origin'], r.json()], ['https://app.test', [1, 2]]);"),
        ("other origins get nothing", "const r = await request(m.createApp('https://app.test'), { path: '/api/items', headers: { Origin: 'https://evil.test' } }); eq(r.headers['access-control-allow-origin'], undefined);"))

    lab("node-env-port", "bind where the container health check can reach", """
Export start(env) returning a promise of a listening http.Server: port env.PORT (default 3000), host env.HOST (default "0.0.0.0", since
a container health check cannot reach a loopback-only socket). GET /health answers "ok".
""", """
const http = require('http');

function start(env = process.env) {
  const server = http.createServer((req, res) => res.end(req.url === '/health' ? 'ok' : ''));
  const port = ⟦Number(env.PORT || 3000)¦3000⟧;
  const host = ⟦env.HOST || '0.0.0.0'¦'127.0.0.1'⟧;
  return new Promise((resolve) => server.listen(port, host, () => resolve(server)));
}

module.exports = { start };
""",
        ("defaults", "const s = await m.start({}); eq([s.address().port, s.address().address], [3000, '0.0.0.0']); eq((await request(s, { path: '/health' })).body, 'ok'); s.close();"),
        ("honours the environment", "process.env.PORT = '8123'; process.env.HOST = '::'; const s = await m.start(); eq([s.address().port, s.address().address], [8123, '::']); s.close();"))

    lab("node-graceful-shutdown", "run shutdown hooks in order, once", """
Export createShutdown(proc): { add(name, fn), run() }. run() awaits hooks in reverse registration order, continues past failures, then
calls proc.exit(1) if any failed else proc.exit(0). SIGTERM and SIGINT trigger it; it runs only once.
""", """
function createShutdown(proc) {
  const hooks = [];
  let running = null;
  const run = () => {
    ⟦if (running) return running;⟧
    running = (async () => {
      let code = 0;
      for (const hook of ⟦[...hooks].reverse()¦hooks⟧) {
        try {
          await hook.fn();
        } catch {
          ⟦code = 1;⟧
        }
      }
      proc.exit(code);
    })();
    return running;
  };
  proc.on('SIGTERM', run);
  proc.on('SIGINT', run);
  return { add: (name, fn) => hooks.push({ name, fn }), run };
}

module.exports = { createShutdown };
""",
        ("reverse order, awaited", "const p = new events(); const log = []; p.exit = (c) => log.push('exit' + c); const s = m.createShutdown(p); s.add('db', async () => log.push('db')); s.add('server', async () => { await wait(5); log.push('server'); }); p.emit('SIGTERM'); p.emit('SIGINT'); await s.run(); await wait(10); eq(log, ['server', 'db', 'exit0']);"),
        ("survives failures", "const p = new events(); const log = []; p.exit = (c) => log.push(c); const s = m.createShutdown(p); s.add('a', () => log.push('a')); s.add('b', () => { throw new Error(); }); await s.run(); eq(log, ['a', 1]);"))

    lab("node-json-body-limit", "enforce the body size limit in bytes", """
Export createServer(limit): POST a JSON body and get it echoed. More than `limit` BYTES (not characters) answers 413; invalid JSON 400.
""", """
const http = require('http');

function createServer(limit) {
  return http.createServer((req, res) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += ⟦chunk.length¦chunk.toString().length⟧;
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (size > limit) {
        res.statusCode = 413;
        return res.end();
      }
      try {
        res.end(JSON.stringify(JSON.parse(⟦Buffer.concat(chunks).toString('utf8')¦chunks.join('')⟧)));
      } catch {
        ⟦res.statusCode = 400;⟧
        res.end();
      }
    });
  });
}

module.exports = { createServer };
""",
        ("counts bytes", "const app = m.createServer(10); eq((await request(app, { method: 'POST', body: '\"abcdefgh\"' })).status, 200); eq((await request(app, { method: 'POST', body: '\"ééééé\"' })).status, 413);"),
        ("bad JSON", "eq((await request(m.createServer(100), { method: 'POST', body: '{' })).status, 400); eq((await request(m.createServer(100), { method: 'POST', body: '{\"a\":\"é\"}' })).json(), { a: 'é' });"))

    lab("node-logging-structure", "emit one structured line per request", """
Export logRequests(handler, write): after each response write ONE JSON string with method, path (no query), status, durationMs and
requestId (from X-Request-Id or a new UUID).
""", """
const crypto = require('crypto');

function logRequests(handler, write) {
  return (req, res) => {
    const started = Date.now();
    const requestId = req.headers['x-request-id'] || crypto.randomUUID();
    res.on('finish', () => {
      write(JSON.stringify({
        method: req.method,
        path: ⟦req.url.split('?')[0]¦req.url⟧,
        status: res.statusCode,
        durationMs: ⟦Date.now() - started¦0⟧,
        requestId,
      }));
    });
    handler(req, res);
  };
}

module.exports = { logRequests };
""",
        ("one line with fields", "const out = []; const app = http.createServer(m.logRequests((q, r) => setTimeout(() => { r.statusCode = 201; r.end(); }, 15), (l) => out.push(l))); await request(app, { method: 'POST', path: '/a?key=secret', headers: { 'X-Request-Id': 'r1' } }); await wait(5); eq(out.length, 1); const e = JSON.parse(out[0]); eq([e.method, e.path, e.status, e.requestId], ['POST', '/a', 201, 'r1']); assert(e.durationMs >= 10, 'duration ' + e.durationMs);"),
        ("generates ids", "const out = []; const app = http.createServer(m.logRequests((q, r) => r.end(), (l) => out.push(JSON.parse(l)))); await request(app, {}); await request(app, {}); await wait(5); assert(out[0].requestId && out[0].requestId !== out[1].requestId, 'unique ids');"))

    lab("node-memory-leak", "stop leaking listeners while waiting for an event", """
Export waitFor(emitter, name, ms): resolve with the next `name` event's value, or reject "timeout". Either way no listener or timer may be
left behind.
""", """
function waitFor(emitter, name, ms) {
  return new Promise((resolve, reject) => {
    const onEvent = (value) => {
      ⟦clearTimeout(timer);⟧
      resolve(value);
    };
    const timer = setTimeout(() => {
      ⟦emitter.off(name, onEvent);⟧
      reject(new Error('timeout'));
    }, ms);
    emitter.⟦once¦on⟧(name, onEvent);
  });
}

module.exports = { waitFor };
""",
        ("resolves and cleans up", "const e = new events(); const p = m.waitFor(e, 'done', 50); e.emit('done', 7); eq(await p, 7); eq(e.listenerCount('done'), 0);"),
        ("timeout leaves nothing", "const e = new events(); for (let i = 0; i < 12; i++) await rejects(m.waitFor(e, 'done', 1), /timeout/); eq(e.listenerCount('done'), 0);"))

    lab("node-rate-limit", "allow bursts with a token bucket limiter", """
Export bucket({ capacity, perSecond, now }) returning allow(key): each key starts with `capacity` tokens and refills continuously at
perSecond, never above capacity.
""", """
function bucket({ capacity, perSecond, now = Date.now }) {
  const keys = new Map();
  return (key) => {
    const t = now();
    const state = keys.get(key) || { tokens: capacity, at: t };
    state.tokens = ⟦Math.min(capacity, state.tokens + ((t - state.at) / 1000) * perSecond)¦state.tokens + ((t - state.at) / 1000) * perSecond⟧;
    ⟦state.at = t;⟧
    keys.set(key, state);
    if (state.tokens < 1) return false;
    ⟦state.tokens -= 1;⟧
    return true;
  };
}

module.exports = { bucket };
""",
        ("bursts then refills", "let t = 0; const allow = m.bucket({ capacity: 3, perSecond: 2, now: () => t }); eq([1, 2, 3, 4].map(() => allow('a')), [true, true, true, false]); eq(allow('b'), true); t = 500; eq([allow('a'), allow('a')], [true, false]);"),
        ("never above capacity", "let t = 0; const allow = m.bucket({ capacity: 2, perSecond: 1, now: () => t }); allow('a'); t = 100000; eq([allow('a'), allow('a'), allow('a')], [true, true, false]); t = 100400; eq(allow('a'), false); t = 100800; eq(allow('a'), false); t = 101000; eq(allow('a'), true);"))

    lab("node-stream-backpressure", "pause the producer until drain", """
Export async writeAll(writable, chunks): write every chunk, waiting for "drain" whenever write() returns false; resolve after end()
finishes, reject if the stream errors.
""", """
const { once } = require('events');

async function writeAll(writable, chunks) {
  for (const chunk of chunks) {
    if (!writable.write(chunk)) ⟦await once(writable, 'drain');⟧
  }
  writable.end();
  ⟦await once(writable, 'finish');⟧
}

module.exports = { writeAll };
""",
        ("respects the buffer", "const got = []; let peak = 0; const w = new stream.Writable({ highWaterMark: 4, write(c, e, cb) { peak = Math.max(peak, this.writableLength); setTimeout(() => { got.push(String(c)); cb(); }, 2); } }); await m.writeAll(w, ['aaa', 'bbb', 'ccc', 'ddd']); eq(got.join(''), 'aaabbbcccddd'); assert(peak <= 6, 'buffered ' + peak);"),
        ("surfaces errors", "const w = new stream.Writable({ highWaterMark: 1, write(c, e, cb) { cb(new Error('disk full')); } }); await rejects(m.writeAll(w, ['a', 'b']), /disk full/);"))

    lab("node-unhandled-rejection", "report only rejections that stay unhandled", """
Export track(proc, report): on "unhandledRejection"(reason, promise) wait 20 ms before reporting; a later "rejectionHandled"(promise)
cancels it.
""", """
function track(proc, report) {
  const pending = new Map();
  proc.on('unhandledRejection', (reason, promise) => {
    pending.set(promise, setTimeout(() => {
      ⟦pending.delete(promise);⟧
      report(reason);
    }, 20));
  });
  proc.on('rejectionHandled', (promise) => {
    ⟦clearTimeout(pending.get(promise));⟧
    pending.delete(promise);
  });
}

module.exports = { track };
""",
        ("reports the unhandled one", "const p = new events(); const got = []; m.track(p, (r) => got.push(r)); const a = {}, b = {}; p.emit('unhandledRejection', 'A', a); p.emit('unhandledRejection', 'B', b); eq(got, []); p.emit('rejectionHandled', a); await wait(50); eq(got, ['B']);"),
        ("late handling is harmless", "const p = new events(); const got = []; m.track(p, (r) => got.push(r)); const a = {}; p.emit('unhandledRejection', 'A', a); await wait(50); p.emit('rejectionHandled', a); eq(got, ['A']);"))

    lab("nodejs-fix-async-await-error-handling", "Fix the Swallowed Error in try/catch", """
Export async readJson(file) returning { ok: true, value } or { ok: false, error: message }. It must never reject, for a missing file or
for bad JSON.
""", """
const fs = require('fs');

async function readJson(file) {
  try {
    const text = ⟦await ⟧fs.promises.readFile(file, 'utf8');
    return { ok: true, value: JSON.parse(text) };
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

module.exports = { readJson };
""",
        ("reads", "fs.writeFileSync('a.json', '{\"n\":1}'); eq(await m.readJson('a.json'), { ok: true, value: { n: 1 } });"),
        ("never rejects", "const a = await m.readJson('missing.json'); eq(a.ok, false); assert(a.error.includes('ENOENT'), a.error); fs.writeFileSync('b.json', 'x'); eq((await m.readJson('b.json')).ok, false);"))

    lab("nodejs-fix-promise-never-resolves", "Fix the Promise That Never Resolves", """
Export listenAsync(server, port): resolve with the server once it listens, reject if listening fails (port in use).
""", """
function listenAsync(server, port) {
  return new Promise((resolve, reject) => {
    server.once('error', ⟦reject¦resolve⟧);
    server.listen(port, ⟦() => resolve(server)¦() => server⟧);
  });
}

module.exports = { listenAsync };
""",
        ("resolves when listening", "const s = http.createServer(); const got = await Promise.race([m.listenAsync(s, 7600), wait(100).then(() => 'hung')]); eq(got === s, true); eq(s.listening, true); s.close();"),
        ("rejects when busy", "const a = http.createServer(); await new Promise((r) => a.listen(7601, r)); await rejects(m.listenAsync(http.createServer(), 7601), /EADDRINUSE/); a.close();"))

    lab("nodejs-impl-config-deepmerge-validate", "Implement a Layered Config Loader (Deep-Merge + Validate)", """
Export loadConfig(files, schema): read the JSON files in order (missing ones are skipped), deep merge them (plain objects merge, anything
else replaces), then check every schema entry { "a.b": type } with typeof; throw "invalid a.b" for the first failure.
""", """
const fs = require('fs');

const plain = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

function merge(a, b) {
  const out = { ...a };
  for (const [k, v] of Object.entries(b)) {
    if (k === '__proto__') continue;
    out[k] = plain(v) && plain(a[k]) ? ⟦merge(a[k], v)⟧ : v;
  }
  return out;
}

function loadConfig(files, schema) {
  let config = {};
  for (const file of files) {
    ⟦if (!fs.existsSync(file)) continue;⟧
    config = merge(config, JSON.parse(fs.readFileSync(file, 'utf8')));
  }
  for (const [dotted, type] of Object.entries(schema)) {
    const value = dotted.split('.').reduce((o, k) => ⟦o?.[k]¦o[k]⟧, config);
    if (typeof value !== type) throw new Error('invalid ' + dotted);
  }
  return config;
}

module.exports = { loadConfig };
""",
        ("merges layers", "fs.writeFileSync('base', '{\"db\":{\"host\":\"a\",\"port\":1},\"tags\":[1,2]}'); fs.writeFileSync('prod', '{\"db\":{\"host\":\"b\"},\"tags\":[3]}'); eq(m.loadConfig(['base', 'absent', 'prod'], { 'db.port': 'number' }), { db: { host: 'b', port: 1 }, tags: [3] });"),
        ("validates", "fs.writeFileSync('base', '{}'); await rejects(async () => m.loadConfig(['base'], { 'db.port': 'number' }), /invalid db\\.port/); eq(m.loadConfig([], {}), {});"))

    lab("nodejs-impl-debounce-deterministic", "Implement debounce with an Injected Clock", """
Export debounce(fn, waitMs, clock = { setTimeout, clearTimeout }) returning a function with cancel(). A burst of calls runs fn once,
waitMs after the last call, with the last arguments and `this`.
""", """
function debounce(fn, waitMs, clock = { setTimeout, clearTimeout }) {
  let timer = null;
  function debounced(...args) {
    ⟦clock.clearTimeout(timer);⟧
    timer = clock.setTimeout(⟦() => fn.apply(this, args)¦fn⟧, waitMs);
  }
  debounced.cancel = () => clock.clearTimeout(timer);
  return debounced;
}

module.exports = { debounce };
""",
        ("runs once with the last call", "let now = 0, id = 0; const jobs = new Map(); const clock = { setTimeout: (f, ms) => (jobs.set(++id, { f, at: now + ms }), id), clearTimeout: (i) => jobs.delete(i) }; const advance = (ms) => { now += ms; for (const [i, j] of jobs) if (j.at <= now) { jobs.delete(i); j.f(); } }; const got = []; const obj = { name: 'o', run: m.debounce(function (x) { got.push(this.name + x); }, 100, clock) }; obj.run(1); advance(60); obj.run(2); advance(60); eq(got, []); advance(40); eq(got, ['o2']);"),
        ("cancel and real timers", "const got = []; const f = m.debounce((x) => got.push(x), 10); f(1); f.cancel(); await wait(30); f(2); f(3); await wait(30); eq(got, [3]);"))

    lab("nodejs-impl-retry-backoff-async", "Implement retry with Exponential Backoff", """
Export retry(fn, { retries, baseMs, sleep }): at most retries + 1 attempts, waiting baseMs * 2 ** i (i from 0) with await sleep(ms);
rethrow the last error.
""", """
async function retry(fn, { retries, baseMs, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) }) {
  for (let i = 0; ; i++) {
    try {
      return ⟦await ⟧fn();
    } catch (e) {
      if (⟦i >= retries¦i > retries⟧) throw e;
      await sleep(⟦baseMs * 2 ** i¦baseMs⟧);
    }
  }
}

module.exports = { retry };
""",
        ("backs off", "let n = 0; const waits = []; eq(await m.retry(async () => { if (++n < 3) throw new Error(); return 'ok'; }, { retries: 5, baseMs: 7, sleep: async (ms) => waits.push(ms) }), 'ok'); eq(waits, [7, 14]);"),
        ("stops", "let n = 0; await rejects(m.retry(async () => { throw new Error('no ' + ++n); }, { retries: 2, baseMs: 1 }), /no 3/);"))

    lab("nodejs-lab-16", "space out reconnect attempts with backoff", """
Export class Reconnector extends EventEmitter: constructor(connect, { baseMs, maxMs }); start() calls async connect(); after a failure
wait min(maxMs, base * 2 ** n) and retry, emitting "retry"(delay); emit "ready" on success; stop() cancels.
""", """
const { EventEmitter } = require('events');

class Reconnector extends EventEmitter {
  constructor(connect, { baseMs, maxMs }) {
    super();
    Object.assign(this, { connect, baseMs, maxMs, failures: 0, stopped: false, timer: null });
  }

  async start() {
    try {
      await this.connect();
      ⟦this.failures = 0;⟧
      this.emit('ready');
    } catch {
      if (this.stopped) return;
      const delay = ⟦Math.min(this.maxMs, this.baseMs * 2 ** this.failures++)¦this.baseMs⟧;
      this.emit('retry', delay);
      this.timer = setTimeout(() => this.start(), delay);
    }
  }

  stop() {
    this.stopped = true;
    ⟦clearTimeout(this.timer);⟧
  }
}

module.exports = { Reconnector };
""",
        ("grows to the cap", "let n = 0; const r = new m.Reconnector(async () => { if (++n < 5) throw new Error(); }, { baseMs: 2, maxMs: 8 }); const got = []; r.on('retry', (d) => got.push(d)).on('ready', () => got.push('ready')); r.start(); await wait(100); eq(got, [2, 4, 8, 8, 'ready']);"),
        ("stop cancels", "let n = 0; const r = new m.Reconnector(async () => { n++; throw new Error(); }, { baseMs: 10, maxMs: 10 }); await r.start(); r.stop(); await wait(40); eq(n, 1);"))

    lab("nodejs-lab-17", "resolve inherited role permissions", """
Export loadPermissions(file, role) from JSON { role: { inherits: [...], permissions: [...] } }: the sorted unique permissions including
inherited ones. Cycles must not loop; an unknown role throws.
""", """
const fs = require('fs');

function loadPermissions(file, role) {
  const roles = JSON.parse(fs.readFileSync(file, 'utf8'));
  const seen = new Set();
  const found = new Set();
  const visit = (name) => {
    ⟦if (seen.has(name)) return;
    seen.add(name);⟧
    if (⟦!Object.hasOwn(roles, name)¦!roles[name]⟧) throw new Error('unknown role ' + name);
    for (const p of roles[name].permissions || []) found.add(p);
    ⟦for (const parent of roles[name].inherits || []) visit(parent);⟧
  };
  visit(role);
  return [...found].sort();
}

module.exports = { loadPermissions };
""",
        ("inherits", "fs.writeFileSync('r', JSON.stringify({ viewer: { permissions: ['read'] }, editor: { inherits: ['viewer'], permissions: ['write'] }, admin: { inherits: ['editor', 'viewer'], permissions: ['delete', 'read'] } })); eq(m.loadPermissions('r', 'admin'), ['delete', 'read', 'write']);"),
        ("cycles and unknown", "fs.writeFileSync('r', JSON.stringify({ a: { inherits: ['b'], permissions: ['x'] }, b: { inherits: ['a'], permissions: ['y'] } })); eq(m.loadPermissions('r', 'a'), ['x', 'y']); await rejects(async () => m.loadPermissions('r', 'constructor'), /unknown role/);"))

    lab("nodejs-lab-18", "memoize an expensive call without key collisions", """
Export memoize(fn) for async fn(...args): cache by the arguments so that (1, "2") and ("1,2") differ and 1 differs from "1"; object key
order must not matter. Do not cache failures.
""", """
const stable = (v) => {
  if (Array.isArray(v)) return '[' + v.map(stable).join(',') + ']';
  if (v && typeof v === 'object') return '{' + Object.keys(v).sort().map((k) => JSON.stringify(k) + ':' + stable(v[k])).join(',') + '}';
  return typeof v + ':' + JSON.stringify(v);
};

function memoize(fn) {
  const cache = new Map();
  return (...args) => {
    const key = ⟦stable(args)¦args.join(',')⟧;
    if (!cache.has(key)) {
      const promise = fn(...args);
      cache.set(key, promise);
      ⟦promise.catch(() => cache.delete(key));⟧
    }
    return cache.get(key);
  };
}

module.exports = { memoize };
""",
        ("distinct arguments", "let n = 0; const f = m.memoize(async () => ++n); await f(1, '2'); await f('1,2'); await f('1', '2'); await f(1, 2); eq(n, 4); await f({ a: 1, b: 2 }); await f({ b: 2, a: 1 }); eq(n, 5);"),
        ("failures retried", "let n = 0; const f = m.memoize(async () => { if (!n++) throw new Error('x'); return 'ok'; }); await rejects(f('k'), /x/); eq(await f('k'), 'ok'); eq(await f('k'), 'ok'); eq(n, 2);"))

    lab("nodejs-lab-19", "stop forged lines in text logs", """
Export createAudit(file): write(user, action) appends exactly one line "ISO-time user action" whatever the input contains: CR, LF and
other control characters become "\\\\xNN".
""", """
const fs = require('fs');

const clean = (s) => String(s).replace(⟦/[\\x00-\\x1f\\x7f\\u2028\\u2029]/g¦/\\n/g⟧, (c) => '\\\\x' + c.charCodeAt(0).toString(16).padStart(2, '0'));

function createAudit(file) {
  return {
    write(user, action) {
      fs.appendFileSync(file, `${new Date().toISOString()} ${⟦clean(user)¦user⟧} ${⟦clean(action)¦action⟧}\\n`);
    },
  };
}

module.exports = { createAudit };
""",
        ("one line each", "const a = m.createAudit('a'); a.write('ann\\n2020-01-01 root', 'login\\r\\nok'); const lines = fs.readFileSync('a', 'utf8').split('\\n'); eq(lines.length, 2); assert(lines[0].endsWith(' ann\\\\x0a2020-01-01 root login\\\\x0d\\\\x0aok'), lines[0]);"),
        ("other controls", "const a = m.createAudit('b'); a.write('x\\u001b[2J', 'y\\u0000'); assert(fs.readFileSync('b', 'utf8').includes('x\\\\x1b[2J y\\\\x00'), 'escaped');"))

    lab("nodejs-lab-20", "select files for an incremental backup", """
Export async incremental(src, dest, since): copy files under src (recursively, keeping paths) whose mtime is newer than `since` (ms) into
dest; resolve the sorted relative paths copied.
""", """
const fs = require('fs').promises;
const path = require('path');

async function incremental(src, dest, since) {
  const copied = [];
  const walk = async (rel) => {
    for (const e of await fs.readdir(path.join(src, rel), { withFileTypes: true })) {
      const child = path.join(rel, e.name);
      if (e.isDirectory()) ⟦await walk(child);⟧
      else if (⟦(await fs.stat(path.join(src, child))).mtimeMs > since¦true⟧) {
        ⟦await fs.mkdir(path.join(dest, rel), { recursive: true });⟧
        await fs.copyFile(path.join(src, child), path.join(dest, child));
        copied.push(child);
      }
    }
  };
  await walk('');
  return copied.sort();
}

module.exports = { incremental };
""",
        ("only newer files", "fs.mkdirSync('s/a/b', { recursive: true }); for (const f of ['s/old', 's/a/new', 's/a/b/deep']) fs.writeFileSync(f, f); fs.utimesSync('s/old', 1000, new Date(1000)); eq(await m.incremental('s', 'd', 5000), ['a/b/deep', 'a/new']); eq(fs.readFileSync('d/a/b/deep', 'utf8'), 's/a/b/deep'); eq(fs.existsSync('d/old'), false);"),
        ("nothing to do", "fs.mkdirSync('s'); fs.writeFileSync('s/f', ''); eq(await m.incremental('s', 'd', Date.now() + 10000), []);"))

    lab("nodejs-lab-21", "aggregate metrics from cluster workers", """
Export aggregate(workers, timeoutMs): each worker is an EventEmitter with send(msg). Send { type: "metrics" }, collect one "message"
{ type: "metrics", requests, errors } from each, and resolve the totals plus `missing` (workers that did not answer in time). Leave no
listeners behind.
""", """
async function aggregate(workers, timeoutMs) {
  const answers = await Promise.all(workers.map((worker) => new Promise((resolve) => {
    const onMessage = (msg) => {
      ⟦if (msg.type !== 'metrics') return;⟧
      done(msg);
    };
    const done = (value) => {
      clearTimeout(timer);
      ⟦worker.off('message', onMessage);⟧
      resolve(value);
    };
    const timer = setTimeout(() => done(null), timeoutMs);
    worker.on('message', onMessage);
    worker.send({ type: 'metrics' });
  })));
  return answers.reduce((t, a) => {
    if (!a) t.missing++;
    else {
      t.requests += ⟦a.requests⟧;
      t.errors += a.errors;
    }
    return t;
  }, { requests: 0, errors: 0, missing: 0 });
}

module.exports = { aggregate };
""",
        ("sums", "const make = (r, e) => { const w = new events(); w.send = () => setTimeout(() => { w.emit('message', { type: 'log' }); w.emit('message', { type: 'metrics', requests: r, errors: e }); }, 2); return w; }; const list = [make(5, 1), make(7, 0)]; eq(await m.aggregate(list, 100), { requests: 12, errors: 1, missing: 0 }); eq(list[0].listenerCount('message'), 0);"),
        ("missing workers", "const silent = new events(); silent.send = () => {}; eq(await m.aggregate([silent], 10), { requests: 0, errors: 0, missing: 1 }); eq(silent.listenerCount('message'), 0);"))

    lab("nodejs-lab-22", "split a Host header into name and port", """
Export parseHost(header, defaultPort) returning { host, port } (host lower case, IPv6 without brackets) or null when invalid (empty, bad
port, extra colons without brackets, spaces or slashes).
""", """
function parseHost(header, defaultPort = 80) {
  const match = String(header || '').match(⟦/^(?:\\[([0-9a-fA-F:.]+)\\]|([A-Za-z0-9.-]+))(?::(\\d{1,5}))?$/¦/^()([^:]*):?(.*)$/⟧);
  if (!match) return null;
  const port = match[3] ? Number(match[3]) : defaultPort;
  if (⟦port < 1 || port > 65535⟧) return null;
  return { host: (match[1] || match[2]).toLowerCase(), port };
}

module.exports = { parseHost };
""",
        ("parses", "eq(m.parseHost('Example.com'), { host: 'example.com', port: 80 }); eq(m.parseHost('db:5432'), { host: 'db', port: 5432 }); eq(m.parseHost('[::1]:8080'), { host: '::1', port: 8080 }); eq(m.parseHost('[fe80::2]', 443), { host: 'fe80::2', port: 443 });"),
        ("rejects", "for (const h of ['', undefined, 'a:0', 'a:70000', 'a:x', '::1', 'a b', 'a/b', 'user@a', 'a:1:2']) eq(m.parseHost(h), null, String(h));"))

    lab("nodejs-lab-23", "migrate stored records to the new schema", """
Export async migrate(src, dest): src has one JSON record per line, { name: "First Last", version? 1 }. Write { first, last, version: 2 } lines
to dest, leaving version 2 records unchanged. Stream it; a bad record rejects and dest must not be created.
""", """
const fs = require('fs');
const { Transform } = require('stream');
const { pipeline } = require('stream/promises');

function upgrade(record) {
  if (record.version === 2) return record;
  const { name, version, ...rest } = record;
  if (typeof name !== 'string') throw new Error('record without name');
  const [first, ...last] = name.trim().split(/\\s+/);
  return { ...rest, first, last: ⟦last.join(' ')¦last[0]⟧, version: 2 };
}

async function migrate(src, dest) {
  let rest = '';
  const convert = (stream, line) => {
    if (line.trim()) stream.push(JSON.stringify(upgrade(JSON.parse(line))) + '\\n');
  };
  const step = new Transform({
    transform(chunk, enc, done) {
      const lines = (rest + chunk).split('\\n');
      rest = lines.pop();
      try {
        lines.forEach((l) => convert(this, l));
        done();
      } catch (e) {
        done(e);
      }
    },
    flush(done) {
      try {
        ⟦convert(this, rest);⟧
        done();
      } catch (e) {
        done(e);
      }
    },
  });
  const tmp = dest + '.tmp';
  await pipeline(fs.createReadStream(src, { highWaterMark: 8 }), step, fs.createWriteStream(⟦tmp¦dest⟧));
  ⟦await fs.promises.rename(tmp, dest);⟧
}

module.exports = { migrate };
""",
        ("converts", "fs.writeFileSync('s', '{\"id\":1,\"name\":\"Ada King Lovelace\"}\\n{\"first\":\"x\",\"last\":\"y\",\"version\":2}\\n{\"name\":\"Cher\",\"version\":1}'); await m.migrate('s', 'd'); eq(fs.readFileSync('d', 'utf8').trim().split('\\n').map(JSON.parse), [{ id: 1, first: 'Ada', last: 'King Lovelace', version: 2 }, { first: 'x', last: 'y', version: 2 }, { first: 'Cher', last: '', version: 2 }]);"),
        ("all or nothing", "fs.writeFileSync('s', '{\"name\":\"A B\"}\\n{\"nom\":1}\\n'); await rejects(m.migrate('s', 'd'), /without name/); eq(fs.existsSync('d'), false);"))

    lab("nodejs-lab-24", "compare API keys in constant time", """
Export requireKey(keys) returning (req, res) => boolean: X-API-Key must equal one of keys. Compare SHA-256 digests with
crypto.timingSafeEqual and check every key; otherwise answer 401.
""", """
const crypto = require('crypto');

const sha = (s) => crypto.createHash('sha256').update(String(s)).digest();

function requireKey(keys) {
  const digests = keys.map(sha);
  return (req, res) => {
    const given = sha(req.headers['x-api-key'] || '');
    let ok = false;
    for (const d of digests) ok = ⟦crypto.timingSafeEqual(d, given) || ok⟧;
    if (⟦ok && Boolean(req.headers['x-api-key'])¦ok⟧) return true;
    res.statusCode = 401;
    res.end();
    return false;
  };
}

module.exports = { requireKey };
""",
        ("accepts any configured key", "const ok = m.requireKey(['alpha', 'beta']); const app = http.createServer((q, r) => ok(q, r) && r.end('in')); for (const k of ['alpha', 'beta']) eq((await request(app, { headers: { 'X-API-Key': k } })).body, 'in');"),
        ("rejects", "let calls = 0; const real = crypto.timingSafeEqual; crypto.timingSafeEqual = (a, b) => { calls++; return real(a, b); }; const ok = m.requireKey(['alpha', 'beta', '']); const app = http.createServer((q, r) => ok(q, r) && r.end('in')); for (const k of ['alph', 'alphax', 'gamma']) eq((await request(app, { headers: { 'X-API-Key': k } })).status, 401, k); eq((await request(app, {})).status, 401); assert(calls >= 9, 'every key compared');"))

    lab("nodejs-lab-25", "match a cron schedule against a time", """
Export matches(expr, date) for five fields (minute hour day month weekday, UTC) with *, lists, ranges and /steps; and nextRun(expr, from)
returning the next matching minute after `from`.
""", """
function field(spec, value, min, max) {
  return spec.split(',').some((part) => {
    const [range, step = '1'] = part.split('/');
    let [lo, hi] = range === '*' ? [min, max] : range.split('-').map(Number);
    if (hi === undefined) hi = part.includes('/') ? max : lo;
    return value >= lo && value <= hi && ⟦(value - lo) % Number(step) === 0¦value % Number(step) === 0⟧;
  });
}

function matches(expr, date) {
  const [mi, h, dom, mon, dow] = expr.trim().split(/\\s+/);
  return field(mi, date.getUTCMinutes(), 0, 59) && field(h, date.getUTCHours(), 0, 23)
    && field(dom, date.getUTCDate(), 1, 31) && field(mon, ⟦date.getUTCMonth() + 1¦date.getUTCMonth()⟧, 1, 12)
    && field(dow, date.getUTCDay(), 0, 6);
}

function nextRun(expr, from) {
  const t = new Date(Math.floor(from.getTime() / 60000) * 60000);
  for (let i = 0; i < 60 * 24 * 366; i++) {
    ⟦t.setTime(t.getTime() + 60000);⟧
    if (matches(expr, t)) return t;
  }
  return null;
}

module.exports = { matches, nextRun };
""",
        ("matches", "const d = new Date('2026-03-02T09:30:00Z'); eq(m.matches('30 9 2 3 1', d), true); eq(m.matches('*/15 8-10 * * 1,3', d), true); eq(m.matches('31 * * * *', d), false); eq(m.matches('* * 1/2 * *', new Date('2026-03-03T00:00:00Z')), true); eq(m.matches('5-40/10 * * * *', new Date('2026-03-02T09:25:00Z')), true);"),
        ("next run", "eq(m.nextRun('0 0 1 * *', new Date('2026-03-02T09:30:20Z')).toISOString(), '2026-04-01T00:00:00.000Z'); eq(m.nextRun('* * * * *', new Date('2026-03-02T09:30:00Z')).toISOString(), '2026-03-02T09:31:00.000Z');"))

    lab("nodejs-lab-26", "serve stale values while revalidating", """
Export swr(fetcher, { freshMs, staleMs, now }) returning get(key). Fresh: cached value. Stale (up to staleMs older): cached value now and
one background refresh. Older or missing: await a new fetch. A failed refresh keeps the stale value.
""", """
function swr(fetcher, { freshMs, staleMs, now = Date.now }) {
  const cache = new Map();
  const refreshing = new Map();
  const refresh = (key) => {
    if (!refreshing.has(key)) {
      refreshing.set(key, fetcher(key)
        .then((value) => {
          cache.set(key, { value, at: now() });
          return value;
        })
        .finally(() => refreshing.delete(key)));
    }
    return ⟦refreshing.get(key)¦fetcher(key)⟧;
  };
  return async (key) => {
    const entry = cache.get(key);
    if (!entry) return refresh(key);
    const age = now() - entry.at;
    if (age < freshMs) return entry.value;
    if (⟦age < freshMs + staleMs¦false⟧) {
      ⟦refresh(key).catch(() => {});⟧
      return entry.value;
    }
    return refresh(key);
  };
}

module.exports = { swr };
""",
        ("stale then refreshed", "let t = 0, n = 0; const get = m.swr(async () => { await wait(2); return ++n; }, { freshMs: 10, staleMs: 100, now: () => t }); eq([await get('k'), await get('k'), n], [1, 1, 1]); t = 50; eq(await Promise.all([get('k'), get('k')]), [1, 1]); await wait(15); eq([await get('k'), n], [2, 2]); t = 500; eq(await get('k'), 3);"),
        ("failed refresh", "let t = 0, fail = false; const get = m.swr(async () => { if (fail) throw new Error('down'); return 'v'; }, { freshMs: 1, staleMs: 100, now: () => t }); await get('k'); fail = true; t = 50; eq(await get('k'), 'v'); await wait(5); eq(await get('k'), 'v'); t = 500; await rejects(get('k'), /down/);"))

    lab("nodejs-lab-27", "route reads to a healthy replica", """
Export router(primaryPort, replicaPorts): { server }. GET requests are proxied to replicas in rotation, skipping ones that refuse the
connection; if all fail use the primary. Other methods go to the primary. Unreachable target: 502.
""", """
const http = require('http');

function router(primaryPort, replicaPorts) {
  let turn = 0;
  const call = (port, req) => new Promise((resolve, reject) => {
    const out = http.request({ port, method: req.method, path: req.url }, resolve);
    out.on('error', reject);
    out.end();
  });
  const server = http.createServer(async (req, res) => {
    let targets = [primaryPort];
    if (⟦req.method === 'GET'¦true⟧) {
      const start = turn++;
      targets = [...replicaPorts.map((_, i) => replicaPorts[(start + i) % replicaPorts.length]), primaryPort];
    }
    for (const port of targets) {
      try {
        const reply = await call(port, req);
        res.writeHead(reply.statusCode, reply.headers);
        return reply.pipe(res);
      } catch {
        ⟦continue;¦break;⟧
      }
    }
    ⟦res.statusCode = 502;⟧
    res.end();
  });
  return { server };
}

module.exports = { router };
""",
        ("rotates reads", "const start = async (port, name) => { const s = http.createServer((q, r) => r.end(name)); await new Promise((r) => s.listen(port, r)); return s; }; await start(8100, 'primary'); await start(8101, 'r1'); await start(8102, 'r2'); const { server } = m.router(8100, [8101, 8102]); const got = []; for (let i = 0; i < 3; i++) got.push((await request(server, {})).body); eq(got, ['r1', 'r2', 'r1']); eq((await request(server, { method: 'POST' })).body, 'primary');"),
        ("fails over", "const s = http.createServer((q, r) => r.end('primary')); await new Promise((r) => s.listen(8110, r)); const live = http.createServer((q, r) => r.end('live')); await new Promise((r) => live.listen(8112, r)); const { server } = m.router(8110, [8111, 8112]); eq((await request(server, {})).body, 'live'); live.close(); eq((await request(server, {})).body, 'primary'); s.close(); eq((await request(server, {})).status, 502);"))

    lab("nodejs-lab-28", "lend pooled connections without leaking them", """
Export class Pool: constructor(create, max); use(fn) lends a connection to async fn and always takes it back; at most max exist; waiters are
served in order. A connection whose use threw with .broken = true is discarded.
""", """
class Pool {
  constructor(create, max) {
    this.create = create;
    this.max = max;
    this.idle = [];
    this.size = 0;
    this.waiters = [];
  }

  async acquire() {
    if (this.idle.length) return this.idle.pop();
    if (this.size < this.max) {
      this.size++;
      return this.create();
    }
    return new Promise((resolve) => this.waiters.push(resolve));
  }

  release(conn) {
    const next = this.waiters.shift();
    if (next) next(conn);
    else this.idle.push(conn);
  }

  async use(fn) {
    const conn = await this.acquire();
    let broken = false;
    try {
      return ⟦await ⟧fn(conn);
    } catch (e) {
      broken = Boolean(e.broken);
      throw e;
    } finally {
      if (!broken) ⟦this.release(conn);⟧
      else {
        ⟦this.size--;
        const next = this.waiters.shift();
        if (next) this.acquire().then(next);⟧
      }
    }
  }
}

module.exports = { Pool };
""",
        ("reuses up to max", "let n = 0; const p = new m.Pool(async () => ++n, 2); const used = await Promise.all([1, 2, 3, 4].map(() => p.use(async (c) => { await wait(3); return c; }))); eq(n, 2); eq(used.sort(), [1, 1, 2, 2]);"),
        ("returns after errors and drops broken", "let n = 0; const p = new m.Pool(async () => ++n, 1); await rejects(p.use(async () => { throw new Error('q'); }), /q/); eq(await p.use(async (c) => c), 1); const bad = p.use(async () => { await wait(3); throw Object.assign(new Error('gone'), { broken: true }); }); const after = p.use(async (c) => c); await rejects(bad, /gone/); eq(await after, 2);"))

    lab("nodejs-lab-29", "check POSIX file permission bits", """
Export audit(dir): the sorted paths (relative) of files that are world writable, plus any "*.key" file readable by group or others.
Walk recursively using fs.statSync(path).mode.
""", """
const fs = require('fs');
const path = require('path');

function audit(dir) {
  const bad = [];
  const walk = (rel) => {
    for (const name of fs.readdirSync(path.join(dir, rel))) {
      const child = path.join(rel, name);
      const stat = fs.statSync(path.join(dir, child));
      if (stat.isDirectory()) {
        ⟦walk(child);⟧
        continue;
      }
      const mode = stat.mode & ⟦0o777¦0xffff⟧;
      if (mode & ⟦0o002¦0o020⟧ || (name.endsWith('.key') && mode & ⟦0o077¦0o007⟧)) bad.push(child);
    }
  };
  walk('');
  return bad.sort();
}

module.exports = { audit };
""",
        ("finds risky files", "fs.mkdirSync('d/sub', { recursive: true }); const make = (f, mode) => { fs.writeFileSync(f, ''); fs.chmodSync(f, mode); }; make('d/ok', 0o644); make('d/shared', 0o664); make('d/open', 0o666); make('d/sub/tls.key', 0o640); make('d/sub/safe.key', 0o600); eq(m.audit('d'), ['open', 'sub/tls.key']);"),
        ("clean", "fs.mkdirSync('e'); eq(m.audit('e'), []);"))

    lab("nodejs-lab-30", "batch lookups to remove N+1 queries", """
Export createLoader(fetchMany): load(id) returns a promise; ids requested in the same tick are fetched with ONE fetchMany(uniqueIds) call
returning a Map. Missing ids resolve null; a failure rejects all.
""", """
function createLoader(fetchMany) {
  let batch = null;
  return function load(id) {
    if (!batch) {
      batch = { ids: new Set() };
      const current = batch;
      current.result = new Promise((resolve, reject) => {
        ⟦setTimeout¦queueNow⟧(() => {
          batch = null;
          fetchMany([...current.ids]).then(resolve, reject);
        }, 0);
      });
    }
    ⟦batch.ids.add(id);⟧
    return batch.result.then((map) => ⟦map.get(id) ?? null¦map.get(id)⟧);
  };
}

const queueNow = (fn) => fn();

module.exports = { createLoader };
""",
        ("one call per tick", "const calls = []; const load = m.createLoader(async (ids) => { calls.push(ids); return new Map(ids.filter((i) => i !== 9).map((i) => [i, 'u' + i])); }); eq(await Promise.all([load(1), load(2), load(1), load(9)]), ['u1', 'u2', 'u1', null]); eq(await load(3), 'u3'); eq(calls, [[1, 2, 9], [3]]);"),
        ("failures", "const load = m.createLoader(async () => { throw new Error('db'); }); const a = load(1), b = load(2); await rejects(a, /db/); await rejects(b, /db/);"))

    lab("nodejs-lab-31", "sample request logs without losing errors", """
Export sampled(handler, write, rate): log every response with status >= 500; of the others log one in `rate` (the 1st, rate+1th, ...).
Lines are "METHOD url status".
""", """
function sampled(handler, write, rate) {
  let count = 0;
  return (req, res) => {
    res.on('finish', () => {
      if (⟦res.statusCode >= 500 || count++ % rate === 0¦count++ % rate === 0⟧) write(`${req.method} ${req.url} ${res.statusCode}`);
    });
    handler(req, res);
  };
}

module.exports = { sampled };
""",
        ("samples successes", "const out = []; const app = http.createServer(m.sampled((q, r) => r.end(), (l) => out.push(l), 3)); for (let i = 1; i <= 7; i++) await request(app, { path: '/' + i }); await wait(5); eq(out, ['GET /1 200', 'GET /4 200', 'GET /7 200']);"),
        ("keeps every error", "const out = []; const app = http.createServer(m.sampled((q, r) => { r.statusCode = q.url === '/e' ? 503 : 200; r.end(); }, (l) => out.push(l), 100)); for (const path of ['/a', '/e', '/b', '/e']) await request(app, { path }); await wait(5); eq(out, ['GET /a 200', 'GET /e 503', 'GET /e 503']);"))

    lab("nodejs-lab-32", "detect missed and failed backups", """
Export check(dir, maxAgeMs, now): dir holds "<db>.status.json" files { at, ok, bytes }. Return sorted problems "db: failed", "db: empty",
"db: stale" or "db: unreadable" (first that applies).
""", """
const fs = require('fs');
const path = require('path');

function check(dir, maxAgeMs, now = Date.now()) {
  const problems = [];
  for (const file of fs.readdirSync(dir).filter((f) => ⟦f.endsWith('.status.json')⟧)) {
    const db = file.slice(0, -'.status.json'.length);
    let status;
    try {
      status = JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8'));
    } catch {
      ⟦problems.push(db + ': unreadable');⟧
      continue;
    }
    if (!status.ok) problems.push(db + ': failed');
    else if (⟦!status.bytes¦false⟧) problems.push(db + ': empty');
    else if (⟦now - status.at > maxAgeMs¦status.at > maxAgeMs⟧) problems.push(db + ': stale');
  }
  return problems.sort();
}

module.exports = { check };
""",
        ("finds problems", "fs.mkdirSync('b'); const put = (n, o) => fs.writeFileSync('b/' + n + '.status.json', JSON.stringify(o)); put('a', { at: 1000, ok: true, bytes: 5 }); put('f', { at: 1000, ok: false, bytes: 0 }); put('e', { at: 1000, ok: true, bytes: 0 }); put('s', { at: 1, ok: true, bytes: 5 }); fs.writeFileSync('b/u.status.json', '{'); fs.writeFileSync('b/readme', 'x'); eq(m.check('b', 100, 1050), ['e: empty', 'f: failed', 's: stale', 'u: unreadable']);"),
        ("healthy", "fs.mkdirSync('b'); fs.writeFileSync('b/a.status.json', JSON.stringify({ at: Date.now(), ok: true, bytes: 1 })); eq(m.check('b', 60000), []);"))

    lab("nodejs-lab-33", "balance connections by least load", """
Export createBalancer(ports): an http.Server proxying each request to the backend with the fewest requests in progress (first port wins a
tie). Count down when the response ends or fails.
""", """
const http = require('http');

function createBalancer(ports) {
  const load = new Map(ports.map((p) => [p, 0]));
  return http.createServer((req, res) => {
    const port = ports.reduce((best, p) => (⟦load.get(p) < load.get(best)¦false⟧ ? p : best));
    load.set(port, load.get(port) + 1);
    let settled = false;
    const release = () => {
      if (settled) return;
      settled = true;
      ⟦load.set(port, load.get(port) - 1);⟧
    };
    const out = http.request({ port, path: req.url }, (reply) => {
      reply.on('end', release);
      reply.pipe(res);
    });
    out.on('error', () => {
      ⟦release();⟧
      res.statusCode = 502;
      res.end();
    });
    out.end();
  });
}

module.exports = { createBalancer };
""",
        ("prefers the idle one", "const held = []; const make = async (port, name) => { const s = http.createServer((q, r) => (q.url === '/slow' ? held.push(r) : r.end(name))); await new Promise((r) => s.listen(port, r)); }; await make(8201, 'a'); await make(8202, 'b'); const lb = m.createBalancer([8201, 8202]); eq((await request(lb, {})).body, 'a'); eq((await request(lb, {})).body, 'a'); const slow = request(lb, { path: '/slow' }); await wait(10); eq((await request(lb, {})).body, 'b'); held[0].end('x'); await slow; await wait(5); eq((await request(lb, {})).body, 'a');"),
        ("frees after errors", "const s = http.createServer((q, r) => r.end('b')); await new Promise((r) => s.listen(8212, r)); const lb = m.createBalancer([8211, 8212]); eq((await request(lb, {})).status, 502); eq((await request(lb, {})).status, 502);"))

    lab("nodejs-lab-34", "build request URLs without injection", """
Export buildUrl(base, segments, query): append each segment percent encoded (reject "", "." and ".." with an Error) to base's path and add
the query params, skipping undefined/null. The host can never change.
""", """
function buildUrl(base, segments, query = {}) {
  const url = new URL(base);
  const parts = segments.map((s) => {
    const text = String(s);
    ⟦if (text === '' || text === '.' || text === '..') throw new Error('bad segment');⟧
    return ⟦encodeURIComponent(text)¦text⟧;
  });
  url.pathname = url.pathname.replace(/\\/$/, '') + '/' + parts.join('/');
  for (const [k, v] of Object.entries(query)) {
    if (⟦v !== undefined && v !== null¦v⟧) url.searchParams.set(k, v);
  }
  return url.href;
}

module.exports = { buildUrl };
""",
        ("encodes", "eq(m.buildUrl('https://api.test/v1/', ['users', 'a/b?c'], { q: 'x&y=1', page: 0, skip: null }), 'https://api.test/v1/users/a%2Fb%3Fc?q=x%26y%3D1&page=0');"),
        ("refuses dot segments", "for (const s of ['', '.', '..']) await rejects(async () => m.buildUrl('https://api.test/v1', [s]), /bad segment/); eq(new URL(m.buildUrl('https://api.test', ['//evil.test'])).hostname, 'api.test');"))

    lab("nodejs-lab-35", "write files atomically", """
Export async writeAtomic(file, data): write to a unique temporary file in the same directory, then rename over `file`. On any failure
remove the temporary file and keep the old content.
""", """
const fs = require('fs').promises;
const path = require('path');
const crypto = require('crypto');

async function writeAtomic(file, data) {
  const tmp = path.join(⟦path.dirname(file)¦'/tmp'⟧, '.' + path.basename(file) + '.' + ⟦crypto.randomUUID()¦'tmp'⟧);
  try {
    await fs.writeFile(tmp, data, { flag: 'wx' });
    await fs.rename(tmp, file);
  } catch (e) {
    ⟦await fs.rm(tmp, { force: true });⟧
    throw e;
  }
}

module.exports = { writeAtomic };
""",
        ("replaces", "fs.mkdirSync('d'); fs.writeFileSync('d/f', 'old'); const moves = []; const real = fs.promises.rename; fs.promises.rename = (a, b) => { moves.push([path.dirname(a), b]); return real(a, b); }; await Promise.all([m.writeAtomic('d/f', 'one'), m.writeAtomic('d/f', 'two')]); eq(moves, [['d', 'd/f'], ['d', 'd/f']]); eq(fs.readdirSync('d'), ['f']);"),
        ("keeps old on failure", "fs.mkdirSync('d'); fs.writeFileSync('d/f', 'old'); fs.promises.rename = async () => { throw new Error('EXDEV'); }; await rejects(m.writeAtomic('d/f', 'new'), /EXDEV/); eq([fs.readdirSync('d'), fs.readFileSync('d/f', 'utf8')], [['f'], 'old']);"))

    lab("nodejs-lab-36", "validate the claims of a signed token", """
Export verify(token, secret, { audience, now }) for "base64url(JSON).hmacHex": return the claims, or throw "bad signature", "expired"
(exp seconds <= now), "not yet valid" (nbf > now) or "wrong audience" (aud string or array).
""", """
const crypto = require('crypto');

function verify(token, secret, { audience, now = Math.floor(Date.now() / 1000) }) {
  const [body, mac, extra] = String(token).split('.');
  const expected = crypto.createHmac('sha256', secret).update(body || '').digest('hex');
  const given = Buffer.from(mac || '');
  if (extra !== undefined || given.length !== expected.length || !crypto.timingSafeEqual(given, Buffer.from(expected))) {
    throw new Error('bad signature');
  }
  const claims = JSON.parse(Buffer.from(body, 'base64url').toString());
  if (⟦typeof claims.exp !== 'number' || claims.exp <= now¦claims.exp < 0⟧) throw new Error('expired');
  if (⟦claims.nbf > now⟧) throw new Error('not yet valid');
  if (![].concat(claims.aud).⟦includes(audience)¦join().includes(audience)⟧) throw new Error('wrong audience');
  return claims;
}

module.exports = { verify };
""",
        ("accepts", "const sign = (c) => { const b = Buffer.from(JSON.stringify(c)).toString('base64url'); return b + '.' + crypto.createHmac('sha256', 'k').update(b).digest('hex'); }; eq(m.verify(sign({ sub: 'a', aud: ['api', 'web'], exp: 200 }), 'k', { audience: 'api', now: 100 }).sub, 'a');"),
        ("rejects", "const sign = (c, k = 'k') => { const b = Buffer.from(JSON.stringify(c)).toString('base64url'); return b + '.' + crypto.createHmac('sha256', k).update(b).digest('hex'); }; const o = { audience: 'api', now: 100 }; const bad = async (t, re) => rejects(async () => m.verify(t, 'k', o), re); await bad(sign({ aud: 'api', exp: 200 }, 'x'), /bad signature/); await bad(sign({ aud: 'api', exp: 100 }), /expired/); await bad(sign({ aud: 'api' }), /expired/); await bad(sign({ aud: 'api', exp: 200, nbf: 101 }), /not yet/); await bad(sign({ aud: 'api-admin', exp: 200 }), /audience/); await bad('abc', /bad signature/);"))

    lab("nodejs-lab-37", "schedule runs without drift", """
Export every(intervalMs, task): call task(n) for n = 1, 2, ... at start + n * intervalMs (compensating for slow tasks, never running two at
once; skip missed slots). Return stop().
""", """
function every(intervalMs, task) {
  const start = Date.now();
  let timer;
  let stopped = false;
  let n = 0;
  const plan = () => {
    const elapsed = Date.now() - start;
    n = Math.max(n + 1, ⟦Math.floor(elapsed / intervalMs) + 1¦0⟧);
    timer = setTimeout(async () => {
      await task(n);
      if (!stopped) plan();
    }, ⟦Math.max(0, start + n * intervalMs - Date.now())¦intervalMs⟧);
  };
  plan();
  return () => {
    ⟦stopped = true;⟧
    clearTimeout(timer);
  };
}

module.exports = { every };
""",
        ("does not drift", "const t0 = Date.now(); const at = []; const stop = m.every(120, async (n) => { at.push([n, Date.now() - t0]); await wait(75); }); await wait(675); stop(); eq(at.map((a) => a[0]), [1, 2, 3, 4, 5]); assert(at[4][1] < 690, 'drifted: ' + at[4][1]);"),
        ("skips missed slots and stops", "const got = []; let live = 0; const stop = m.every(80, async (n) => { assert(++live === 1, 'overlap'); got.push(n); await wait(200); live--; }); await wait(420); stop(); const count = got.length; await wait(320); eq(got.length, count); eq(got.slice(0, 2), [1, 4]);"))

    lab("nodejs-lab-38", "honour Cache-Control freshness", """
Export createCache(port, now): get(path) fetches from the server on `port`, reusing a body while age < max-age (s-maxage wins). Never store
no-store or private responses; no-cache is always refetched.
""", """
const http = require('http');

function createCache(port, now = Date.now) {
  const store = new Map();
  const fetch = (path) => new Promise((resolve, reject) => {
    const req = http.request({ port, path }, (res) => {
      let body = '';
      res.on('data', (c) => (body += c));
      res.on('end', () => resolve({ body, control: res.headers['cache-control'] || '' }));
    });
    req.on('error', reject);
    req.end();
  });
  return async function get(path) {
    const hit = store.get(path);
    if (hit && now() < hit.until) return hit.body;
    const { body, control } = await fetch(path);
    const age = control.match(/s-maxage=(\\d+)/) || control.match(/max-age=(\\d+)/);
    if (age && ⟦!/no-store|private|no-cache/.test(control)¦!/no-store/.test(control)⟧) {
      store.set(path, { body, until: now() + Number(age[1]) * ⟦1000¦1⟧ });
    }
    return body;
  };
}

module.exports = { createCache };
""",
        ("reuses while fresh", "let n = 0; const s = http.createServer((q, r) => { r.setHeader('Cache-Control', q.url === '/s' ? 'max-age=1, s-maxage=100' : 'public, max-age=10'); r.end('v' + ++n); }); await new Promise((r) => s.listen(8300, r)); let t = 0; const get = m.createCache(8300, () => t); eq(await get('/a'), 'v1'); t = 9999; eq(await get('/a'), 'v1'); t = 10000; eq(await get('/a'), 'v2'); eq(await get('/s'), 'v3'); t = 60000; eq(await get('/s'), 'v3'); s.close();"),
        ("respects directives", "let n = 0; const s = http.createServer((q, r) => { r.setHeader('Cache-Control', { '/a': 'no-store, max-age=60', '/b': 'private, max-age=60', '/c': 'no-cache, max-age=60', '/d': '' }[q.url]); r.end('v' + ++n); }); await new Promise((r) => s.listen(8301, r)); const get = m.createCache(8301, () => 0); for (const p of ['/a', '/b', '/c', '/d']) assert((await get(p)) !== (await get(p)), p); s.close();"))

    lab("nodejs-lab-39", "apply a replication log in order", """
Export class Replica extends EventEmitter: receive({ seq, key, value }) applies entries strictly in seq order starting at 1, buffering gaps
and ignoring duplicates. Emit "applied"(seq) for each, and "gap"(expected) when an entry arrives early.
""", """
const { EventEmitter } = require('events');

class Replica extends EventEmitter {
  data = {};
  next = 1;
  pending = new Map();

  receive(entry) {
    if (⟦entry.seq < this.next¦false⟧) return;
    this.pending.set(entry.seq, entry);
    if (entry.seq > this.next) this.emit('gap', this.next);
    ⟦while (this.pending.has(this.next)) {¦if (this.pending.has(this.next)) {⟧
      const { key, value } = this.pending.get(this.next);
      this.pending.delete(this.next);
      this.data[key] = value;
      this.emit('applied', this.next++);
    }
  }
}

module.exports = { Replica };
""",
        ("orders entries", "const r = new m.Replica(); const got = []; r.on('applied', (s) => got.push(s)).on('gap', (e) => got.push('gap' + e)); r.receive({ seq: 2, key: 'a', value: 2 }); r.receive({ seq: 3, key: 'b', value: 3 }); r.receive({ seq: 1, key: 'a', value: 1 }); eq(got, ['gap1', 'gap1', 1, 2, 3]); eq(r.data, { a: 2, b: 3 });"),
        ("ignores duplicates", "const r = new m.Replica(); let n = 0; r.on('applied', () => n++); r.receive({ seq: 1, key: 'a', value: 1 }); r.receive({ seq: 1, key: 'a', value: 99 }); eq([n, r.data.a], [1, 1]);"))

    lab("nodejs-lab-40", "drop dead connections with heartbeats", """
Export heartbeat(clients, intervalMs): every interval, remove and destroy() clients that did not emit "pong" since the last ping, then
ping() the rest. clients is a Set of EventEmitters. Return stop().
""", """
function heartbeat(clients, intervalMs) {
  const alive = new WeakMap();
  const timer = setInterval(() => {
    for (const client of clients) {
      if (!alive.has(client)) {
        alive.set(client, true);
        client.on('pong', () => alive.set(client, true));
      }
      if (⟦!alive.get(client)⟧) {
        ⟦clients.delete(client);⟧
        client.destroy();
        continue;
      }
      ⟦alive.set(client, false);⟧
      client.ping();
    }
  }, intervalMs);
  return () => clearInterval(timer);
}

module.exports = { heartbeat };
""",
        ("drops the silent", "const log = []; const make = (name, answers) => { const c = new events(); c.ping = () => answers && setTimeout(() => c.emit('pong'), 1); c.destroy = () => log.push(name); return c; }; const set = new Set([make('ok', true), make('dead', false)]); const stop = m.heartbeat(set, 100); await wait(550); stop(); eq(log, ['dead']); eq(set.size, 1);"),
        ("stop", "let n = 0; const c = new events(); c.ping = () => n++; c.destroy = () => {}; const stop = m.heartbeat(new Set([c]), 5); stop(); await wait(30); eq(n, 0);"))

    lab("nodejs-lab-41", "evaluate allow and deny policies", """
Export authorize(policies) returning (req, res, next) where policies = [{ effect, method, path }] ("*" wildcard, path may end in "*"). Any
matching deny wins, then any allow; otherwise 403.
""", """
function authorize(policies) {
  const hit = (p, req) => (p.method === '*' || p.method === req.method)
    && (p.path.endsWith('*') ? req.url.split('?')[0].startsWith(p.path.slice(0, -1)) : req.url.split('?')[0] === p.path);
  return (req, res, next) => {
    const matched = policies.filter((p) => hit(p, req));
    if (⟦!matched.some((p) => p.effect === 'deny') && matched.some((p) => p.effect === 'allow')¦matched[0]?.effect === 'allow'⟧) return next();
    res.statusCode = 403;
    res.end();
  };
}

module.exports = { authorize };
""",
        ("deny wins", "const mw = m.authorize([{ effect: 'allow', method: '*', path: '/api/*' }, { effect: 'deny', method: 'DELETE', path: '*' }, { effect: 'deny', method: '*', path: '/api/admin' }]); const app = http.createServer((q, r) => mw(q, r, () => r.end('ok'))); const s = async (method, path) => (await request(app, { method, path })).status; eq([await s('GET', '/api/a'), await s('DELETE', '/api/a'), await s('GET', '/api/admin?x=1')], [200, 403, 403]);"),
        ("default deny", "const mw = m.authorize([]); eq((await request(http.createServer((q, r) => mw(q, r, () => r.end())), {})).status, 403);"))

    lab("nodejs-lab-42", "find the slowest endpoints", """
Export async slowest(logFile, n): each line is JSON { method, path, ms }. Return the n endpoints "METHOD path" with the highest average ms as
[{ endpoint, avg, count }] (numeric ids in paths become ":id"). Skip bad lines.
""", """
const fs = require('fs');

async function slowest(logFile, n) {
  const stats = new Map();
  for (const line of (await fs.promises.readFile(logFile, 'utf8')).split('\\n')) {
    let entry;
    try {
      entry = JSON.parse(line);
    } catch {
      continue;
    }
    const endpoint = `${entry.method} ${⟦entry.path.split('?')[0].replace(/\\/\\d+(?=\\/|$)/g, '/:id')¦entry.path⟧}`;
    const s = stats.get(endpoint) || { total: 0, count: 0 };
    s.total += entry.ms;
    s.count++;
    stats.set(endpoint, s);
  }
  return [...stats]
    .map(([endpoint, s]) => ({ endpoint, avg: ⟦s.total / s.count¦s.total⟧, count: s.count }))
    .sort((a, b) => ⟦b.avg - a.avg¦a.avg - b.avg⟧)
    .slice(0, n);
}

module.exports = { slowest };
""",
        ("ranks by average", "const l = (path, ms, method = 'GET') => JSON.stringify({ method, path, ms }); fs.writeFileSync('log', [l('/u/1', 10), l('/u/2?x=1', 30), 'junk', l('/fast', 1), l('/fast', 1), l('/slow', 100, 'POST')].join('\\n')); eq(await m.slowest('log', 2), [{ endpoint: 'POST /slow', avg: 100, count: 1 }, { endpoint: 'GET /u/:id', avg: 20, count: 2 }]);"),
        ("empty", "fs.writeFileSync('log', ''); eq(await m.slowest('log', 3), []);"))

    lab("nodejs-lab-43", "plan log file rotation", """
Export async rotate(dir, name, keep): shift name.1..name.(keep-1) up, move name to name.1, create an empty name and delete anything numbered
above keep. Missing files are fine.
""", """
const fs = require('fs').promises;
const path = require('path');

async function rotate(dir, name, keep) {
  const numbers = (await fs.readdir(dir))
    .filter((f) => f.startsWith(name + '.'))
    .map((f) => Number(f.slice(name.length + 1)))
    .filter(Number.isInteger)
    .sort(⟦(a, b) => b - a¦(a, b) => a - b⟧);
  for (const n of numbers) {
    const from = path.join(dir, `${name}.${n}`);
    if (⟦n >= keep¦n > keep⟧) await fs.unlink(from);
    else await fs.rename(from, path.join(dir, `${name}.${n + 1}`));
  }
  const live = path.join(dir, name);
  try {
    await fs.rename(live, live + '.1');
  } catch (e) {
    ⟦if (e.code !== 'ENOENT') throw e;⟧
  }
  await fs.writeFile(live, '');
}

module.exports = { rotate };
""",
        ("shifts and prunes", "fs.mkdirSync('d'); for (const [f, v] of [['a', '0'], ['a.1', '1'], ['a.2', '2'], ['a.3', '3'], ['a.9', '9'], ['b', 'b']]) fs.writeFileSync('d/' + f, v); await m.rotate('d', 'a', 3); eq(fs.readdirSync('d'), ['a', 'a.1', 'a.2', 'a.3', 'b']); eq(['a', 'a.1', 'a.2', 'a.3'].map((f) => fs.readFileSync('d/' + f, 'utf8')), ['', '0', '1', '2']);"),
        ("first rotation", "fs.mkdirSync('e'); await m.rotate('e', 'a', 2); eq(fs.readdirSync('e'), ['a']);"))

    lab("nodejs-lab-44", "snapshot state without shared references", """
Export createState(initial): { update(fn), snapshot(), on } (an EventEmitter). update lets fn mutate a private draft; if it throws nothing
changes. snapshot() is a deep copy (Date, Map and nested arrays included). Emit "change"(snapshot).
""", """
const { EventEmitter } = require('events');

function copy(v) {
  if (v instanceof Date) return new Date(v);
  if (v instanceof Map) return new Map([...v].map(([k, x]) => [k, copy(x)]));
  if (Array.isArray(v)) return v.map(copy);
  if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, ⟦copy(x)¦x⟧]));
  return v;
}

function createState(initial) {
  let state = ⟦copy(initial)¦initial⟧;
  const api = new EventEmitter();
  api.snapshot = () => copy(state);
  api.update = (fn) => {
    const draft = ⟦copy(state)¦state⟧;
    fn(draft);
    state = draft;
    api.emit('change', api.snapshot());
  };
  return api;
}

module.exports = { createState };
""",
        ("isolated copies", "const input = { list: [{ n: 1 }], at: new Date(0), m: new Map([['a', { v: 1 }]]) }; const s = m.createState(input); input.list[0].n = 9; const a = s.snapshot(); a.list[0].n = 5; a.m.get('a').v = 5; const b = s.snapshot(); eq([b.list[0].n, b.m.get('a').v, b.at instanceof Date], [1, 1, true]);"),
        ("failed update changes nothing", "const s = m.createState({ n: { c: 1 } }); let events = 0; s.on('change', () => events++); await rejects(async () => s.update((d) => { d.n.c = 2; throw new Error('stop'); }), /stop/); eq([s.snapshot().n.c, events], [1, 0]); s.update((d) => d.n.c++); eq([s.snapshot().n.c, events], [2, 1]);"))

    lab("nodejs-lab-45", "keep one leader with expiring leases", """
Export async tryAcquire(file, id, ttlMs, now): resolve true when id holds the lease: create it, renew its own, or take over an expired one;
false while another's is current. The file is JSON { id, expires }. release(file, id) removes only its own.
""", """
const fs = require('fs').promises;

async function read(file) {
  try {
    return JSON.parse(await fs.readFile(file, 'utf8'));
  } catch (e) {
    if (e.code !== 'ENOENT') throw e;
    return null;
  }
}

async function tryAcquire(file, id, ttlMs, now = Date.now()) {
  const lease = JSON.stringify({ id, expires: now + ttlMs });
  try {
    await fs.writeFile(file, lease, { flag: ⟦'wx'¦'w'⟧ });
    return true;
  } catch (e) {
    if (e.code !== 'EEXIST') throw e;
  }
  const current = await read(file);
  if (current && ⟦current.id !== id && current.expires > now¦current.id !== id⟧) return false;
  await fs.writeFile(file, lease);
  return true;
}

async function release(file, id) {
  const current = await read(file);
  if (⟦current && current.id === id¦current⟧) await fs.unlink(file);
}

module.exports = { tryAcquire, release };
""",
        ("one holder", "eq(await Promise.all([m.tryAcquire('l', 'a', 100, 0), m.tryAcquire('l', 'b', 100, 0)]), [true, false]); eq(await m.tryAcquire('l', 'a', 100, 50), true); eq(await m.tryAcquire('l', 'b', 100, 149), false); eq(await m.tryAcquire('l', 'b', 100, 150), true);"),
        ("release own only", "await m.tryAcquire('l', 'a', 100, 0); await m.release('l', 'b'); eq(fs.existsSync('l'), true); await m.release('l', 'a'); eq(fs.existsSync('l'), false); await m.release('l', 'a');"))

    lab("nodejs-lab-46", "cache DNS answers and rotate addresses", """
Export createResolver(lookup, now): async resolve(name). lookup(name) returns { addresses, ttl (s) }. Cache until the ttl passes, rotate the
address list by one on each call, share concurrent lookups, and keep the old answer if a refresh fails.
""", """
function createResolver(lookup, now = Date.now) {
  const cache = new Map();
  const inflight = new Map();
  const refresh = (name) => {
    if (!inflight.has(name)) {
      inflight.set(name, lookup(name)
        .then(({ addresses, ttl }) => cache.set(name, { addresses, until: now() + ttl * 1000, turn: 0 }))
        .finally(() => inflight.delete(name)));
    }
    return inflight.get(name);
  };
  return async function resolve(name) {
    let entry = cache.get(name);
    if (!entry || ⟦now() >= entry.until¦false⟧) {
      try {
        await refresh(name);
      } catch (e) {
        ⟦if (!entry) throw e;⟧
      }
      entry = cache.get(name);
    }
    const at = ⟦entry.turn++ % entry.addresses.length¦0⟧;
    return [...entry.addresses.slice(at), ...entry.addresses.slice(0, at)];
  };
}

module.exports = { createResolver };
""",
        ("rotates and expires", "let t = 0, n = 0; const r = m.createResolver(async () => { n++; await wait(3); return { addresses: ['a', 'b', 'c'], ttl: 5 }; }, () => t); const [x, y] = await Promise.all([r('h'), r('h')]); eq([x, y, n], [['a', 'b', 'c'], ['b', 'c', 'a'], 1]); eq(await r('h'), ['c', 'a', 'b']); t = 5000; eq([await r('h'), n], [['a', 'b', 'c'], 2]);"),
        ("stale on failure", "let t = 0, fail = false; const r = m.createResolver(async () => { if (fail) throw new Error('SERVFAIL'); return { addresses: ['a'], ttl: 1 }; }, () => t); await r('h'); fail = true; t = 9000; eq(await r('h'), ['a']); await rejects(r('other'), /SERVFAIL/);"))

    lab("nodejs-lab-47", "multipart upload parts", """
Export createUpload(dir): addPart(number, data) saves dir/part-<number>; complete(total, dest) concatenates parts 1..total in number order
into dest, failing with "missing part N" (writing nothing), then removes the parts.
""", """
const fs = require('fs').promises;
const path = require('path');

function createUpload(dir) {
  const part = (n) => path.join(dir, 'part-' + n);
  return {
    async addPart(number, data) {
      await fs.mkdir(dir, { recursive: true });
      await fs.writeFile(part(number), data);
    },
    async complete(total, dest) {
      const have = new Set(await fs.readdir(dir));
      const numbers = Array.from({ length: total }, (_, i) => i + 1);
      for (const n of numbers) ⟦if (!have.has('part-' + n)) throw new Error('missing part ' + n);⟧
      const chunks = await Promise.all(numbers.map((n) => fs.readFile(part(n))));
      await fs.writeFile(dest, ⟦Buffer.concat(chunks)¦chunks.join(',')⟧);
      ⟦await Promise.all(numbers.map((n) => fs.unlink(part(n))));⟧
    },
  };
}

module.exports = { createUpload };
""",
        ("assembles in numeric order", "const u = m.createUpload('up'); for (const n of [11, 2, 1, 3, 4, 5, 6, 7, 8, 9, 10]) await u.addPart(n, '[' + n + ']'); await u.complete(11, 'out'); eq(fs.readFileSync('out', 'utf8'), '[1][2][3][4][5][6][7][8][9][10][11]'); eq(fs.readdirSync('up'), []);"),
        ("missing part", "const u = m.createUpload('up'); await u.addPart(1, 'a'); await u.addPart(3, 'c'); await rejects(u.complete(3, 'out'), /missing part 2/); eq(fs.existsSync('out'), false); eq(fs.readdirSync('up').length, 2);"))

    lab("nodejs-lab-48", "lock out failed logins", """
Export createLockout({ max, lockMs, now }): attempt(user, ok) returns "ok", "failed" or "locked". After max consecutive failures the user
(case insensitive) is locked for lockMs, even with the right password; emit "locked"(user) once.
""", """
const { EventEmitter } = require('events');

function createLockout({ max, lockMs, now = Date.now }) {
  const users = new Map();
  const events = new EventEmitter();
  events.attempt = (name, ok) => {
    const user = ⟦name.toLowerCase()¦name⟧;
    const state = users.get(user) || { fails: 0, until: 0 };
    users.set(user, state);
    if (⟦now() < state.until⟧) return 'locked';
    if (ok) {
      ⟦state.fails = 0;⟧
      return 'ok';
    }
    if (++state.fails >= max) {
      state.until = now() + lockMs;
      state.fails = 0;
      events.emit('locked', user);
      return 'locked';
    }
    return 'failed';
  };
  return events;
}

module.exports = { createLockout };
""",
        ("locks then releases", "let t = 0; const l = m.createLockout({ max: 3, lockMs: 100, now: () => t }); const got = []; l.on('locked', (u) => got.push(u)); eq([l.attempt('Ann', false), l.attempt('ann', false), l.attempt('ANN', false), l.attempt('ann', true)], ['failed', 'failed', 'locked', 'locked']); t = 100; eq(l.attempt('ann', true), 'ok'); eq(got, ['ann']);"),
        ("success resets", "const l = m.createLockout({ max: 2, lockMs: 100, now: () => 0 }); eq([l.attempt('b', false), l.attempt('b', true), l.attempt('b', false)], ['failed', 'ok', 'failed']);"))

    lab("nodejs-lab-49", "never overlap job runs", """
Export exclusive(job) returning trigger(): if the job is running, do not start another; instead run it once more after it finishes. Every
trigger() promise resolves after a run that started after the call. Failures do not block later runs.
""", """
function exclusive(job) {
  let running = null;
  let queued = null;
  const start = () => {
    running = Promise.resolve().then(job).⟦finally¦then⟧(() => (running = null));
    return running;
  };
  return function trigger() {
    if (!running) return start();
    if (⟦!queued⟧) {
      queued = running.catch(() => {}).then(() => {
        ⟦queued = null;⟧
        return start();
      });
    }
    return queued;
  };
}

module.exports = { exclusive };
""",
        ("one follow up", "let live = 0, peak = 0, runs = 0; const t = m.exclusive(async () => { peak = Math.max(peak, ++live); await wait(8); live--; runs++; }); await Promise.all([t(), t(), t(), t()]); eq([runs, peak], [2, 1]); await t(); eq(runs, 3);"),
        ("failures", "let n = 0; const t = m.exclusive(async () => { await wait(3); if (++n === 1) throw new Error('first'); }); const a = t(), b = t(); await rejects(a, /first/); await b; await t(); eq(n, 3);"))

    lab("nodejs-lab-50", "cache keys never mix users", """
Export cached(handler) for GET responses: the key must include method, path with query and the Authorization header (hashed), so one user's
response is never served to another. Do not cache responses with status other than 200.
""", """
const crypto = require('crypto');

function cached(handler) {
  const store = new Map();
  return (req, res) => {
    const who = crypto.createHash('sha256').update(req.headers.authorization || '').digest('hex');
    const key = ⟦`${req.method} ${req.url} ${who}`¦req.url.split('?')[0]⟧;
    if (req.method === 'GET' && store.has(key)) return res.end(store.get(key));
    const end = res.end.bind(res);
    res.end = (body) => {
      if (⟦req.method === 'GET' && res.statusCode === 200⟧) store.set(key, body);
      return end(body);
    };
    handler(req, res);
  };
}

module.exports = { cached };
""",
        ("separates users and queries", "let n = 0; const app = http.createServer(m.cached((q, r) => r.end((q.headers.authorization || 'anon') + q.url + ' ' + ++n))); const get = async (path, a) => (await request(app, { path, headers: a ? { Authorization: a } : {} })).body; eq(await get('/me?x=1', 'ann'), 'ann/me?x=1 1'); eq(await get('/me?x=1', 'bob'), 'bob/me?x=1 2'); eq(await get('/me?x=2', 'ann'), 'ann/me?x=2 3'); eq(await get('/me?x=1', 'ann'), 'ann/me?x=1 1'); eq(await get('/me?x=1'), 'anon/me?x=1 4');"),
        ("only successful GETs", "let n = 0; const app = http.createServer(m.cached((q, r) => { r.statusCode = q.url === '/e' ? 500 : 200; r.end(String(++n)); })); eq([(await request(app, { path: '/e' })).body, (await request(app, { path: '/e' })).body], ['1', '2']); eq([(await request(app, { method: 'POST' })).body, (await request(app, {})).body, (await request(app, { method: 'POST' })).body], ['3', '4', '5']);"))
