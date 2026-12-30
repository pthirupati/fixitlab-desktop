"""Node labs 076-100."""


def add(lab):
    lab(76, "Workers: drain a queue on shutdown", """
Export class Worker: push(job) returns false once stopping; start() processes jobs one at a time; async stop() finishes the queued jobs
and then resolves.
""", """
class Worker {
  jobs = [];
  stopping = false;
  running = null;

  push(job) {
    ⟦if (this.stopping) return false;⟧
    this.jobs.push(job);
    this.start();
    return true;
  }

  start() {
    if (this.running) return;
    this.running = (async () => {
      while (this.jobs.length) await this.jobs.shift()();
      ⟦this.running = null;⟧
    })();
  }

  async stop() {
    this.stopping = true;
    ⟦await this.running;⟧
  }
}

module.exports = { Worker };
""",
        ("finishes queued work", "const w = new m.Worker(); const done = []; const job = (n) => async () => { await wait(5); done.push(n); }; w.push(job(1)); w.push(job(2)); const stopped = w.stop(); eq(w.push(job(3)), false); await stopped; eq(done, [1, 2]);"),
        ("restarts after idle", "const w = new m.Worker(); const done = []; w.push(async () => done.push('a')); await wait(10); w.push(async () => done.push('b')); await wait(10); eq(done, ['a', 'b']); await w.stop();"))

    lab(77, "Security: validate input against a schema", """
Export validate(schema, data) where schema = { field: { type: "string"|"number"|"boolean", required?, max? } }. Return a list of
"field: reason" errors ("required", "type", "max", "unknown"). max is string length or number value.
""", """
function validate(schema, data) {
  const errors = [];
  for (const [field, rule] of Object.entries(schema)) {
    const value = data[field];
    if (value === undefined) {
      if (rule.required) errors.push(field + ': required');
      continue;
    }
    if (⟦typeof value !== rule.type || Number.isNaN(value)¦false⟧) errors.push(field + ': type');
    else if (rule.max !== undefined && (⟦rule.type === 'string' ? value.length : value⟧) > rule.max) errors.push(field + ': max');
  }
  for (const field of Object.keys(data)) if (⟦!Object.hasOwn(schema, field)¦!(field in schema)⟧) errors.push(field + ': unknown');
  return errors;
}

module.exports = { validate };
""",
        ("reports problems", "const s = { name: { type: 'string', required: true, max: 3 }, age: { type: 'number', max: 10 } }; eq(m.validate(s, { name: 'abcd', age: '4' }), ['name: max', 'age: type']); eq(m.validate(s, { age: 11 }), ['name: required', 'age: max']); eq(m.validate(s, { name: 'ab', age: 10 }), []);"),
        ("rejects unknown keys", "eq(m.validate({}, JSON.parse('{\"__proto__\": 1, \"constructor\": 2, \"x\": 3}')), ['__proto__: unknown', 'constructor: unknown', 'x: unknown']);"))

    lab(78, "Observability: stream server sent events", """
Export createServer(bus): GET /events keeps the response open with Content-Type text/event-stream and writes "data: <json>\\n\\n" for
every bus "event"; remove the listener when the client closes.
""", """
const http = require('http');

function createServer(bus) {
  return http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' });
    const send = (data) => res.write(⟦`data: ${JSON.stringify(data)}\\n\\n`¦JSON.stringify(data)⟧);
    bus.on('event', send);
    res.on('close', () => ⟦bus.off('event', send)¦undefined⟧);
    res.write(': connected\\n\\n');
  });
}

module.exports = { createServer };
""",
        ("streams and cleans up", "const bus = new events(); const s = m.createServer(bus); await new Promise((r) => s.listen(7100, r)); let text = ''; let res; const req = http.request({ port: 7100, path: '/events' }, (r) => { res = r; r.on('data', (c) => (text += c)); }); req.end(); await wait(10); bus.emit('event', { n: 1 }); bus.emit('event', 'two'); await wait(10); assert(text.includes('data: {\"n\":1}\\n\\ndata: \"two\"\\n\\n'), text); eq(res.headers['content-type'], 'text/event-stream'); req.destroy(); await wait(10); eq(bus.listenerCount('event'), 0);"),
        ("one listener per client", "const bus = new events(); const s = m.createServer(bus); await new Promise((r) => s.listen(7101, r)); const a = http.request({ port: 7101 }, (r) => r.resume()); a.end(); const b = http.request({ port: 7101 }, (r) => r.resume()); b.end(); await wait(10); eq(bus.listenerCount('event'), 2); a.destroy(); await wait(10); eq(bus.listenerCount('event'), 1); b.destroy();"))

    lab(79, "Database: a lock file", """
Export async withLock(lockFile, fn): create the lock exclusively (retry every 5 ms while it exists, give up after 200 ms with "lock
timeout"), run fn, and always remove the lock.
""", """
const fs = require('fs').promises;

async function withLock(lockFile, fn) {
  const deadline = Date.now() + 200;
  for (;;) {
    try {
      await fs.writeFile(lockFile, 'locked', ⟦{ flag: 'wx' }¦{}⟧);
      break;
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      if (⟦Date.now() > deadline⟧) throw new Error('lock timeout');
      await new Promise((r) => setTimeout(r, 5));
    }
  }
  try {
    return await fn();
  } finally {
    ⟦await fs.unlink(lockFile);⟧
  }
}

module.exports = { withLock };
""",
        ("excludes", "let inside = 0, peak = 0; const task = () => m.withLock('l', async () => { peak = Math.max(peak, ++inside); await wait(10); inside--; return 1; }); eq(await Promise.all([task(), task(), task()]), [1, 1, 1]); eq([peak, fs.existsSync('l')], [1, false]);"),
        ("releases on failure and times out", "await rejects(m.withLock('l', async () => { throw new Error('x'); }), /x/); eq(fs.existsSync('l'), false); fs.writeFileSync('l', 'held'); await rejects(m.withLock('l', async () => 1), /lock timeout/); eq(fs.existsSync('l'), true);"))

    lab(80, "Deployment: check the environment first", """
Export async preflight({ dirs, files, port }): resolve a list of problems: "missing dir X", "missing file X", "port N in use". Dirs must be
directories and files must be files. Leave the port free afterwards.
""", """
const fs = require('fs').promises;
const http = require('http');

async function isA(p, kind) {
  try {
    return (await fs.stat(p))[kind]();
  } catch {
    return false;
  }
}

async function preflight({ dirs = [], files = [], port }) {
  const problems = [];
  for (const d of dirs) if (!(await isA(d, ⟦'isDirectory'¦'isFile'⟧))) problems.push('missing dir ' + d);
  for (const f of files) if (!(await isA(f, 'isFile'))) problems.push('missing file ' + f);
  if (port) {
    await new Promise((resolve) => {
      const probe = http.createServer();
      probe.once('error', () => {
        ⟦problems.push(`port ${port} in use`);⟧
        resolve();
      });
      probe.listen(port, () => ⟦probe.close(resolve)¦resolve()⟧);
    });
  }
  return problems;
}

module.exports = { preflight };
""",
        ("all good", "fs.mkdirSync('d'); fs.writeFileSync('f', ''); eq(await m.preflight({ dirs: ['d'], files: ['f'], port: 7200 }), []); eq(await m.preflight({ port: 7200 }), []);"),
        ("lists problems", "fs.mkdirSync('d'); fs.writeFileSync('f', ''); const s = http.createServer(); await new Promise((r) => s.listen(7201, r)); eq(await m.preflight({ dirs: ['f', 'd'], files: ['d', 'nope'], port: 7201 }), ['missing dir f', 'missing file d', 'missing file nope', 'port 7201 in use']); s.close();"))

    lab(81, "HTTP: proxy to an upstream", """
Export createProxy(port): forward method, path, headers and body to the upstream on port, adding X-Forwarded-For with the client address;
relay status, headers and body. An unreachable upstream answers 502.
""", """
const http = require('http');

function createProxy(port) {
  return http.createServer((req, res) => {
    const headers = { ...req.headers, 'x-forwarded-for': req.socket.remoteAddress };
    const upstream = http.request({ port, method: req.method, path: ⟦req.url¦'/'⟧, headers }, (from) => {
      res.writeHead(⟦from.statusCode¦200⟧, from.headers);
      from.pipe(res);
    });
    upstream.on('error', () => {
      ⟦res.statusCode = 502;⟧
      res.end();
    });
    ⟦req.pipe(upstream);¦upstream.end();⟧
  });
}

module.exports = { createProxy };
""",
        ("relays everything", "const s = http.createServer((q, r) => { let b = ''; q.on('data', (c) => (b += c)); q.on('end', () => { r.writeHead(201, { 'x-up': 'yes' }); r.end([q.method, q.url, b, Boolean(q.headers['x-forwarded-for'])].join('|')); }); }); await new Promise((r) => s.listen(7300, r)); const r = await request(m.createProxy(7300), { method: 'POST', path: '/a?b=1', body: 'hi' }); eq([r.status, r.headers['x-up'], r.body], [201, 'yes', 'POST|/a?b=1|hi|true']); s.close();"),
        ("502 when down", "eq((await request(m.createProxy(7399), {})).status, 502);"))

    lab(82, "Middleware: a per route middleware stack", """
Export class Router: use(fn), get(path, ...fns), handle(req, res). Global middleware runs first in registration order, then the route's;
each calls next() to continue. No route gives 404 (global ones still run).
""", """
class Router {
  globals = [];
  routes = {};

  use(fn) {
    this.globals.push(fn);
  }

  get(path, ...fns) {
    this.routes[path] = fns;
  }

  handle = (req, res) => {
    const route = req.method === 'GET' ? this.routes[req.url] : undefined;
    const stack = [...this.globals, ...(route || [])];
    let i = 0;
    const next = () => {
      const fn = stack[⟦i++¦++i⟧];
      if (fn) return fn(req, res, next);
      ⟦res.statusCode = 404;⟧
      res.end();
    };
    next();
  };
}

module.exports = { Router };
""",
        ("orders middleware", "const r = new m.Router(); r.use((q, s, n) => { q.t = ['g1']; n(); }); r.get('/a', (q, s, n) => { q.t.push('r1'); n(); }, (q, s) => s.end(q.t.join())); r.use((q, s, n) => { q.t.push('g2'); n(); }); eq((await request(http.createServer(r.handle), { path: '/a' })).body, 'g1,g2,r1');"),
        ("404", "const r = new m.Router(); let n = 0; r.use((q, s, next) => { n++; next(); }); r.get('/a', (q, s) => s.end('a')); const app = http.createServer(r.handle); eq((await request(app, { path: '/b' })).status, 404); eq((await request(app, { path: '/a', method: 'POST' })).status, 404); eq(n, 2);"))

    lab(83, "Config: validate and freeze", """
Export buildConfig(input): require name (non-empty string) and replicas (integer 1..20, default 1); return a deeply frozen copy, without
freezing or keeping references to the input.
""", """
function deepFreeze(value) {
  if (value && typeof value === 'object') {
    Object.values(value).forEach(⟦deepFreeze¦(v) => v⟧);
    Object.freeze(value);
  }
  return value;
}

function buildConfig(input) {
  const config = { replicas: 1, ...⟦structuredCopy(input)¦input⟧ };
  if (typeof config.name !== 'string' || !config.name.trim()) throw new Error('name is required');
  if (⟦!Number.isInteger(config.replicas) || config.replicas < 1 || config.replicas > 20⟧) throw new Error('replicas must be 1..20');
  return deepFreeze(config);
}

const structuredCopy = (v) => JSON.parse(JSON.stringify(v));

module.exports = { buildConfig };
""",
        ("freezes a copy", "const input = { name: 'api', limits: { cpu: 1 }, tags: ['a'] }; const c = m.buildConfig(input); eq([c.replicas, Object.isFrozen(c.limits), Object.isFrozen(c.tags)], [1, true, true]); input.limits.cpu = 9; eq(c.limits.cpu, 1); eq(Object.isFrozen(input.limits), false);"),
        ("validates", "for (const bad of [{}, { name: ' ' }, { name: 'a', replicas: 0 }, { name: 'a', replicas: 21 }, { name: 'a', replicas: '2' }]) await rejects(async () => m.buildConfig(bad));"))

    lab(84, "Logging: tail new lines of a file", """
Export createTail(file): read() returns the complete lines appended since the last call (an unfinished line waits). If the file shrank
(rotated/truncated) start from the beginning. A missing file gives [].
""", """
const fs = require('fs');

function createTail(file) {
  let offset = 0;
  return {
    read() {
      if (!fs.existsSync(file)) return [];
      const text = fs.readFileSync(file, 'utf8');
      if (⟦text.length < offset⟧) offset = 0;
      const fresh = text.slice(offset);
      const end = fresh.lastIndexOf('\\n');
      if (end < 0) return [];
      offset += ⟦end + 1¦fresh.length⟧;
      return fresh.slice(0, end).split('\\n');
    },
  };
}

module.exports = { createTail };
""",
        ("follows appends", "const t = m.createTail('f'); eq(t.read(), []); fs.writeFileSync('f', 'a\\nb\\npar'); eq(t.read(), ['a', 'b']); eq(t.read(), []); fs.appendFileSync('f', 'tial\\n'); eq(t.read(), ['partial']);"),
        ("handles truncation", "fs.writeFileSync('f', 'long line one\\nlong line two\\n'); const t = m.createTail('f'); t.read(); fs.writeFileSync('f', 'new\\n'); eq(t.read(), ['new']);"))

    lab(85, "Streams: CSV to JSON lines", """
Export csvToJson() returning a Transform: the first line is the header; each later line becomes one JSON object line. Fields may be quoted
and contain commas or doubled quotes. Skip empty lines.
""", """
const { Transform } = require('stream');

function parse(line) {
  const out = [''];
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (quoted && c === '"' && line[i + 1] === '"') {
      ⟦out[out.length - 1] += '"';
      i++;⟧
    } else if (c === '"') quoted = !quoted;
    else if (c === ',' && ⟦!quoted¦true⟧) out.push('');
    else out[out.length - 1] += c;
  }
  return out;
}

function csvToJson() {
  let rest = '';
  let header = null;
  const take = (stream, raw) => {
    const line = raw.replace(/\\r$/, '');
    if (!line) return;
    const cells = parse(line);
    if (!header) header = cells;
    else stream.push(JSON.stringify(Object.fromEntries(header.map((h, i) => [h, cells[i] ?? '']))) + '\\n');
  };
  return new Transform({
    transform(chunk, enc, done) {
      const lines = (rest + chunk).split('\\n');
      rest = lines.pop();
      for (const l of lines) take(this, l);
      done();
    },
    flush(done) {
      ⟦take(this, rest);⟧
      done();
    },
  });
}

module.exports = { csvToJson };
""",
        ("converts", "const t = m.csvToJson(); let out = ''; t.on('data', (c) => (out += c)); t.write('name,no'); t.write('te\\r\\nann,\"a, b\"\\r\\n\\nbo,\"say \"\"hi\"\"\"'); t.end(); await events.once(t, 'end'); eq(out.trim().split('\\n').map(JSON.parse), [{ name: 'ann', note: 'a, b' }, { name: 'bo', note: 'say \"hi\"' }]);"),
        ("short rows", "const t = m.csvToJson(); let out = ''; t.on('data', (c) => (out += c)); t.end('a,b\\n1\\n'); await events.once(t, 'end'); eq(out, '{\"a\":\"1\",\"b\":\"\"}\\n');"))

    lab(86, "Workers: coalesce duplicate jobs", """
Export singleFlight(fn): the returned (key) function shares one in-flight promise per key; once settled (either way) the next call runs
again.
""", """
function singleFlight(fn) {
  const running = new Map();
  return (key) => {
    if (running.has(key)) return ⟦running.get(key)¦fn(key)⟧;
    const promise = fn(key).⟦finally¦then⟧(() => running.delete(key));
    running.set(key, promise);
    return promise;
  };
}

module.exports = { singleFlight };
""",
        ("shares in flight", "let n = 0; const f = m.singleFlight(async (k) => { await wait(5); return k + ++n; }); eq(await Promise.all([f('a'), f('a'), f('b')]), ['a1', 'a1', 'b2']); eq(await f('a'), 'a3');"),
        ("failure is not cached", "let n = 0; const f = m.singleFlight(async () => { if (!n++) throw new Error('first'); return 'ok'; }); await rejects(f('k'), /first/); eq(await f('k'), 'ok');"))

    lab(87, "Security: throttle login by address", """
Export createServer(check, { max, windowMs, now }): POST /login with JSON {user, password} answers 200 when check(user, password) is true
and 401 otherwise. After max failures from one address inside the window answer 429 without calling check. Success clears the count.
""", """
const http = require('http');

function createServer(check, { max, windowMs, now = Date.now }) {
  const failures = new Map();
  return http.createServer((req, res) => {
    let text = '';
    req.on('data', (c) => (text += c));
    req.on('end', () => {
      const ip = req.socket.remoteAddress;
      const recent = (failures.get(ip) || []).filter((t) => ⟦now() - t < windowMs¦true⟧);
      const send = (status) => {
        res.statusCode = status;
        res.end();
      };
      if (⟦recent.length >= max¦recent.length > max⟧) return send(429);
      const { user, password } = JSON.parse(text);
      if (check(user, password)) {
        ⟦failures.delete(ip);⟧
        return send(200);
      }
      failures.set(ip, [...recent, now()]);
      send(401);
    });
  });
}

module.exports = { createServer };
""",
        ("locks out", "let t = 0, calls = 0; const app = m.createServer((u, p) => { calls++; return p === 'ok'; }, { max: 2, windowMs: 100, now: () => t }); const login = async (password, ip = '1.1.1.1') => (await request(app, { method: 'POST', path: '/login', ip, body: JSON.stringify({ user: 'a', password }) })).status; eq([await login('x'), await login('x'), await login('ok')], [401, 401, 429]); eq(calls, 2); eq(await login('ok', '2.2.2.2'), 200); t = 101; eq(await login('ok'), 200);"),
        ("success resets", "const app = m.createServer((u, p) => p === 'ok', { max: 2, windowMs: 1000 }); const login = async (password) => (await request(app, { method: 'POST', body: JSON.stringify({ user: 'a', password }) })).status; eq([await login('x'), await login('ok'), await login('x'), await login('x'), await login('ok')], [401, 200, 401, 401, 429]);"))

    lab(88, "Observability: watch event loop lag", """
Export monitorLag(intervalMs, thresholdMs, onLag): every interval measure how late the timer fired and call onLag(lagMs) when above the
threshold. Return stop().
""", """
function monitorLag(intervalMs, thresholdMs, onLag) {
  let last = Date.now();
  const timer = setInterval(() => {
    const now = Date.now();
    const lag = ⟦now - last - intervalMs¦now - last⟧;
    ⟦last = now;⟧
    if (lag > thresholdMs) onLag(lag);
  }, intervalMs);
  return ⟦() => clearInterval(timer)¦() => {}⟧;
}

module.exports = { monitorLag };
""",
        ("quiet when healthy, loud when blocked", "const got = []; const stop = m.monitorLag(10, 50, (l) => got.push(l)); await wait(80); eq(got.length, 0); const until = Date.now() + 120; while (Date.now() < until) {} await wait(40); eq(got.length, 1); assert(got[0] >= 80, 'lag ' + got[0]); stop();"),
        ("stop ends it", "const got = []; const stop = m.monitorLag(5, -100, (l) => got.push(l)); await wait(30); stop(); const n = got.length; await wait(30); assert(n > 0, 'ran'); eq(got.length, n);"))

    lab(89, "Database: snapshot and compact", """
Export async compact(logFile, snapshotFile): apply log lines ({"k":..,"v":..}; v null deletes) on top of the snapshot (JSON object, may be
absent), write the new snapshot atomically, then empty the log.
""", """
const fs = require('fs').promises;

async function compact(logFile, snapshotFile) {
  let state = {};
  try {
    state = JSON.parse(await fs.readFile(snapshotFile, 'utf8'));
  } catch (e) {
    if (e.code !== 'ENOENT') throw e;
  }
  for (const line of (await fs.readFile(logFile, 'utf8')).split('\\n').filter(Boolean)) {
    const { k, v } = JSON.parse(line);
    if (⟦v === null¦!v⟧) delete state[k];
    else state[k] = v;
  }
  ⟦await fs.writeFile(snapshotFile + '.tmp', JSON.stringify(state));
  await fs.rename(snapshotFile + '.tmp', snapshotFile);¦await fs.writeFile(snapshotFile, JSON.stringify(state));⟧
  ⟦await fs.writeFile(logFile, '');⟧
}

module.exports = { compact };
""",
        ("applies the log", "fs.writeFileSync('s', '{\"a\":1,\"b\":2}'); fs.writeFileSync('l', '{\"k\":\"a\",\"v\":null}\\n{\"k\":\"c\",\"v\":0}\\n'); await m.compact('l', 's'); eq(JSON.parse(fs.readFileSync('s', 'utf8')), { b: 2, c: 0 }); eq(fs.readFileSync('l', 'utf8'), '');"),
        ("safe on failure", "fs.writeFileSync('s', '{\"a\":1}'); fs.writeFileSync('l', '{\"k\":\"b\",\"v\":2}\\nbroken\\n'); await rejects(m.compact('l', 's')); eq(fs.readFileSync('s', 'utf8'), '{\"a\":1}'); assert(fs.readFileSync('l', 'utf8').includes('broken'), 'log kept'); const names = []; const real = fs.promises.rename; fs.promises.rename = (a, b) => { names.push(b); return real(a, b); }; fs.writeFileSync('l', ''); await m.compact('l', 's'); eq(names, ['s']);"))

    lab(90, "Deployment: roll out in waves", """
Export async rollout(hosts, deploy, healthy, waveSize): deploy each wave in parallel, then check every host of that wave; on any unhealthy
or failed host stop. Return { done: [...], failed: [...] }.
""", """
async function rollout(hosts, deploy, healthy, waveSize) {
  const done = [];
  for (let i = 0; i < hosts.length; i += waveSize) {
    const wave = hosts.slice(i, ⟦i + waveSize¦waveSize⟧);
    const results = await Promise.all(wave.map(async (host) => {
      try {
        await deploy(host);
        return (await healthy(host)) ? null : host;
      } catch {
        return ⟦host¦null⟧;
      }
    }));
    const failed = results.filter(Boolean);
    done.push(...wave.filter((h) => !failed.includes(h)));
    if (failed.length) ⟦return { done, failed };⟧
  }
  return { done, failed: [] };
}

module.exports = { rollout };
""",
        ("rolls through", "const seen = []; eq(await m.rollout(['a', 'b', 'c', 'd', 'e'], async (h) => seen.push(h), async () => true, 2), { done: ['a', 'b', 'c', 'd', 'e'], failed: [] }); eq(seen, ['a', 'b', 'c', 'd', 'e']);"),
        ("stops on failure", "const seen = []; const out = await m.rollout(['a', 'b', 'c', 'd', 'e'], async (h) => { seen.push(h); if (h === 'c') throw new Error(); }, async (h) => h !== 'd', 2); eq(out, { done: ['a', 'b'], failed: ['c', 'd'] }); eq(seen, ['a', 'b', 'c', 'd']);"))

    lab(91, "HTTP: handle client aborts", """
Export createServer(work): GET /job awaits work(signal) and answers its result. If the client goes away first, abort the signal and do not
write a response.
""", """
const http = require('http');

function createServer(work) {
  return http.createServer(async (req, res) => {
    const controller = new AbortController();
    ⟦res.on('close', () => {
      if (!res.writableEnded) controller.abort();
    });⟧
    const result = await work(controller.signal).catch(() => null);
    if (⟦controller.signal.aborted⟧) return;
    res.end(String(result));
  });
}

module.exports = { createServer };
""",
        ("answers normally", "let signal; const app = m.createServer(async (s) => { signal = s; return 'done'; }); eq((await request(app, {})).body, 'done'); await wait(5); eq(signal.aborted, false);"),
        ("aborts the work", "let signal, release; const s = m.createServer((sig) => new Promise((r) => { signal = sig; release = r; })); await new Promise((r) => s.listen(7400, r)); const req = http.request({ port: 7400, path: '/job' }); req.on('error', () => {}); req.end(); await wait(10); req.destroy(); await wait(10); eq(signal.aborted, true); release('late'); await wait(5); s.close();"))

    lab(92, "Middleware: idempotency keys", """
Export idempotent(): (req, res, next) for POST with an Idempotency-Key header: replay the stored status and body for a repeated key, and
answer 409 while the first is still running. Other requests pass through.
""", """
function idempotent() {
  const seen = new Map();
  return (req, res, next) => {
    const key = req.headers['idempotency-key'];
    if (req.method !== 'POST' || !key) return next();
    const entry = seen.get(key);
    if (entry) {
      res.statusCode = ⟦entry.done ? entry.status : 409¦entry.status⟧;
      return res.end(entry.body);
    }
    const record = { done: false };
    ⟦seen.set(key, record);⟧
    const end = res.end.bind(res);
    res.end = (body) => {
      ⟦Object.assign(record, { done: true, status: res.statusCode, body });⟧
      return end(body);
    };
    next();
  };
}

module.exports = { idempotent };
""",
        ("replays", "let n = 0; const mw = m.idempotent(); const app = http.createServer((q, r) => mw(q, r, () => { r.statusCode = 201; r.end('order ' + ++n); })); const post = async (k) => { const r = await request(app, { method: 'POST', headers: k ? { 'Idempotency-Key': k } : {} }); return [r.status, r.body]; }; eq([await post('a'), await post('a'), await post('b'), await post(), await post()], [[201, 'order 1'], [201, 'order 1'], [201, 'order 2'], [201, 'order 3'], [201, 'order 4']]);"),
        ("409 while running", "const mw = m.idempotent(); let release; const app = http.createServer((q, r) => mw(q, r, () => { release = () => r.end('ok'); })); const o = { method: 'POST', headers: { 'Idempotency-Key': 'k' } }; const first = request(app, o); await wait(5); eq((await request(app, o)).status, 409); release(); eq((await first).body, 'ok'); eq((await request(app, o)).body, 'ok');"))

    lab(93, "Config: compare two configurations", """
Export diffConfig(before, after) returning sorted lines "+ a.b", "- a.c", "~ a.d" for added, removed and changed leaf paths. Arrays
compare as whole values.
""", """
const isObject = (v) => v && typeof v === 'object' && !Array.isArray(v);

function flatten(value, prefix = '', out = {}) {
  for (const [k, v] of Object.entries(value)) {
    if (isObject(v)) flatten(v, ⟦prefix + k + '.'¦k + '.'⟧, out);
    else out[prefix + k] = JSON.stringify(v);
  }
  return out;
}

function diffConfig(before, after) {
  const a = flatten(before);
  const b = flatten(after);
  const lines = [];
  for (const k of Object.keys(b)) if (!(k in a)) lines.push('+ ' + k);
  for (const k of Object.keys(a)) {
    if (!(k in b)) ⟦lines.push('- ' + k);⟧
    else if (⟦a[k] !== b[k]⟧) lines.push('~ ' + k);
  }
  return lines.sort((x, y) => x.slice(2).localeCompare(y.slice(2)));
}

module.exports = { diffConfig };
""",
        ("lists changes", "eq(m.diffConfig({ db: { pool: { max: 5 }, host: 'a' }, tags: [1] }, { db: { pool: { max: 9 } }, tags: [1], log: 'x' }), ['- db.host', '~ db.pool.max', '+ log']);"),
        ("arrays and equality", "eq(m.diffConfig({ a: [1, 2], b: { c: null } }, { a: [1, 2], b: { c: null } }), []); eq(m.diffConfig({ a: [1, 2] }, { a: [2, 1] }), ['~ a']);"))

    lab(94, "Logging: sample under load", """
Export createSampler(write, perSecond, now): log(level, msg) writes errors always; other levels at most perSecond per one-second window,
and at the start of the next window reports "dropped N".
""", """
function createSampler(write, perSecond, now = Date.now) {
  let windowStart = now();
  let used = 0;
  let dropped = 0;
  return {
    log(level, msg) {
      if (⟦now() - windowStart >= 1000⟧) {
        if (dropped) write('dropped ' + dropped);
        windowStart = now();
        used = 0;
        ⟦dropped = 0;⟧
      }
      if (⟦level === 'error'¦false⟧) return write(msg);
      if (used < perSecond) {
        used++;
        write(msg);
      } else dropped++;
    },
  };
}

module.exports = { createSampler };
""",
        ("caps and reports", "let t = 0; const out = []; const s = m.createSampler((l) => out.push(l), 2, () => t); for (const x of 'abcd') s.log('info', x); s.log('error', 'E'); t = 1000; s.log('info', 'e'); t = 2000; s.log('info', 'f'); eq(out, ['a', 'b', 'E', 'dropped 2', 'e', 'f']);"),
        ("errors do not use budget", "const out = []; const s = m.createSampler((l) => out.push(l), 1, () => 0); s.log('error', 1); s.log('error', 2); s.log('debug', 3); eq(out, [1, 2, 3]);"))

    lab(95, "Streams: paginate a source with async iteration", """
Export pages(fetchPage) returning a Readable (object mode) of items: call fetchPage(cursor) -> { items, next } starting with null until
next is null. Errors must surface on the stream.
""", """
const { Readable } = require('stream');

function pages(fetchPage) {
  return Readable.from((async function* () {
    let cursor = null;
    do {
      const page = await fetchPage(cursor);
      yield* page.items;
      cursor = ⟦page.next⟧;
    } while (⟦cursor !== null¦false⟧);
  })());
}

module.exports = { pages };
""",
        ("walks all pages", "const data = { null: { items: [1, 2], next: 'b' }, b: { items: [], next: 'c' }, c: { items: [3], next: null } }; const got = []; for await (const x of m.pages(async (c) => data[c])) got.push(x); eq(got, [1, 2, 3]);"),
        ("errors", "await rejects((async () => { for await (const x of m.pages(async (c) => { if (c) throw new Error('page 2'); return { items: [1], next: 'n' }; })) x; })(), /page 2/);"))

    lab(96, "Workers: schedule by priority with ageing", """
Export class Scheduler: add(name, priority); next() returns the name with the highest effective priority (priority + rounds waited) and
ages the others by one. Ties go to the oldest.
""", """
class Scheduler {
  jobs = [];

  add(name, priority) {
    this.jobs.push({ name, priority, age: 0 });
  }

  next() {
    if (!this.jobs.length) return null;
    let best = 0;
    this.jobs.forEach((j, i) => {
      if (⟦j.priority + j.age > this.jobs[best].priority + this.jobs[best].age¦j.priority > this.jobs[best].priority⟧) best = i;
    });
    const [job] = this.jobs.splice(best, 1);
    ⟦this.jobs.forEach((j) => j.age++);⟧
    return job.name;
  }
}

module.exports = { Scheduler };
""",
        ("priority then age", "const s = new m.Scheduler(); s.add('low', 1); s.add('high', 3); s.add('high2', 3); eq([s.next(), s.next(), s.next(), s.next()], ['high', 'high2', 'low', null]);"),
        ("no starvation", "const s = new m.Scheduler(); s.add('low', 0); const got = []; for (let i = 0; i < 5; i++) { s.add('h' + i, 2); got.push(s.next()); } assert(got.includes('low'), got.join());"))

    lab(97, "Security: keep secrets out of errors", """
Export createServer(handler): run async handler(req); on failure answer 500 {"error":"internal error","id":ID} where ID is a random UUID,
and write "ID stack" to the log function. Nothing from the error may reach the client.
""", """
const http = require('http');
const crypto = require('crypto');

function createServer(handler, log) {
  return http.createServer(async (req, res) => {
    try {
      res.end(await handler(req));
    } catch (e) {
      const id = ⟦crypto.randomUUID()¦'1'⟧;
      ⟦log(id + ' ' + e.message + '\\n' + e.stack);⟧
      res.statusCode = 500;
      res.end(JSON.stringify({ error: ⟦'internal error'¦e.message⟧, id }));
    }
  });
}

module.exports = { createServer };
""",
        ("passes success through", "eq((await request(m.createServer(async () => 'fine', () => {}), {})).body, 'fine');"),
        ("hides and correlates", "const logs = []; const app = m.createServer(async () => { throw new Error('connect postgres://admin:pw@db'); }, (l) => logs.push(l)); const a = await request(app, {}); const b = await request(app, {}); eq([a.status, a.json().error], [500, 'internal error']); assert(!a.body.includes('postgres'), a.body); assert(a.json().id !== b.json().id, 'unique id'); assert(logs[0].startsWith(a.json().id) && logs[0].includes('postgres://'), 'logged');"))

    lab(98, "Observability: a health history", """
Export createHealth(check, size): async poll() records {ok, at}; status() returns "up" when the last poll passed and fewer than half of the
kept polls failed, "degraded" when the last passed otherwise, "down" when the last failed, "unknown" before any.
""", """
function createHealth(check, size) {
  const history = [];
  return {
    history,
    async poll() {
      let ok = false;
      try {
        ok = ⟦(await check()) !== false¦Boolean(check())⟧;
      } catch {
        ok = false;
      }
      history.push({ ok, at: Date.now() });
      if (history.length > size) ⟦history.shift();⟧
    },
    status() {
      if (!history.length) return 'unknown';
      if (⟦!history[history.length - 1].ok⟧) return 'down';
      return history.filter((h) => !h.ok).length * 2 < history.length ? 'up' : 'degraded';
    },
  };
}

module.exports = { createHealth };
""",
        ("states", "const q = [true, false, true, true, true]; const h = m.createHealth(async () => q.shift(), 4); eq(h.status(), 'unknown'); const got = []; for (let i = 0; i < 5; i++) { await h.poll(); got.push(h.status()); } eq(got, ['up', 'down', 'up', 'up', 'up']); eq(h.history.length, 4);"),
        ("degraded and throwing", "let n = 0; const h = m.createHealth(async () => { if (n++ < 2) throw new Error(); return true; }, 4); await h.poll(); eq(h.status(), 'down'); await h.poll(); await h.poll(); eq(h.status(), 'degraded');"))

    lab(99, "Database: connect with backoff", """
Export async connect(open, { attempts, baseMs, sleep }): call open() until it resolves, waiting baseMs, 2x, 4x ... between tries via
sleep(ms). Do not retry errors with .fatal = true; rethrow the last error.
""", """
async function connect(open, { attempts, baseMs, sleep }) {
  for (let n = 0; ; n++) {
    try {
      return await open();
    } catch (e) {
      if (⟦e.fatal || n >= attempts - 1¦n >= attempts⟧) throw e;
      await sleep(⟦baseMs * 2 ** n¦baseMs * n⟧);
    }
  }
}

module.exports = { connect };
""",
        ("backs off", "let n = 0; const waits = []; const out = await m.connect(async () => { if (++n < 4) throw new Error('down'); return 'db'; }, { attempts: 5, baseMs: 10, sleep: async (ms) => waits.push(ms) }); eq([out, waits], ['db', [10, 20, 40]]);"),
        ("gives up", "let n = 0; await rejects(m.connect(async () => { throw new Error('try ' + ++n); }, { attempts: 3, baseMs: 1, sleep: async () => {} }), /try 3/); n = 0; await rejects(m.connect(async () => { n++; throw Object.assign(new Error('bad password'), { fatal: true }); }, { attempts: 3, baseMs: 1, sleep: async () => {} }), /password/); eq(n, 1);"))

    lab(100, "Deployment: a graceful service", """
Export async startService({ port, dbFile }): load the JSON at dbFile (fail to start if missing), listen, and serve GET /count with the
number of keys. Return { stop() } which closes the server and writes {"stoppedAt": n} into the JSON.
""", """
const fs = require('fs').promises;
const http = require('http');

async function startService({ port, dbFile }) {
  const db = JSON.parse(await fs.readFile(dbFile, 'utf8'));
  const server = http.createServer((req, res) => {
    if (req.url !== '/count') res.statusCode = 404;
    res.end(String(Object.keys(db).length));
  });
  await new Promise((resolve, reject) => {
    ⟦server.once('error', reject);⟧
    server.listen(port, resolve);
  });
  return {
    async stop() {
      ⟦await new Promise((resolve) => server.close(resolve));⟧
      db.stoppedAt = Date.now();
      ⟦await fs.writeFile(dbFile, JSON.stringify(db));⟧
    },
  };
}

module.exports = { startService };
""",
        ("serves and stops", "fs.writeFileSync('db', '{\"a\":1,\"b\":2}'); const s = await m.startService({ port: 7500, dbFile: 'db' }); eq((await request(7500, { path: '/count' })).body, '2'); await s.stop(); await rejects(request(7500, {}), /ECONNREFUSED/); eq(typeof JSON.parse(fs.readFileSync('db', 'utf8')).stoppedAt, 'number');"),
        ("fails to start", "await rejects(m.startService({ port: 7501, dbFile: 'missing' }), /ENOENT/); fs.writeFileSync('db', '{}'); const busy = http.createServer(); await new Promise((r) => busy.listen(7502, r)); await rejects(m.startService({ port: 7502, dbFile: 'db' }), /EADDRINUSE/); busy.close();"))
