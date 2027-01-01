"""Node labs 026-050."""


def add(lab):
    lab(26, "Workers: a fixed size pool", """
Export class Pool { constructor(size, work) ... run(task) } returning a promise of work(task). At most `size` run at once, waiting tasks
start in order, and a failing task rejects only its own promise.
""", """
class Pool {
  constructor(size, work) {
    this.size = size;
    this.work = work;
    this.busy = 0;
    this.waiting = [];
  }

  run(task) {
    return new Promise((resolve, reject) => {
      this.waiting.push({ task, resolve, reject });
      this.next();
    });
  }

  next() {
    if (this.busy >= this.size || !this.waiting.length) return;
    const { task, resolve, reject } = this.waiting.shift();
    this.busy++;
    Promise.resolve()
      .then(() => this.work(task))
      .then(resolve, reject)
      .⟦finally¦then⟧(() => {
        this.busy--;
        ⟦this.next();⟧
      });
  }
}

module.exports = { Pool };
""",
        ("limits and orders", "let live = 0, peak = 0; const started = []; const p = new m.Pool(2, async (n) => { started.push(n); peak = Math.max(peak, ++live); await wait(4); live--; return n * 2; }); eq(await Promise.all([1, 2, 3, 4, 5].map((n) => p.run(n))), [2, 4, 6, 8, 10]); eq([peak, started], [2, [1, 2, 3, 4, 5]]);"),
        ("survives failures", "const p = new m.Pool(1, async (n) => { if (n === 1) throw new Error('one'); return n; }); const a = p.run(1), b = p.run(2); await rejects(a, /one/); eq(await b, 2);"))

    lab(27, "Security: allow only listed hosts", """
Export allowHosts(hosts) returning (req, res) => boolean: true when the Host header (port ignored, case ignored) is listed; otherwise it
answers 421 and returns false. Lookalike hosts must not pass.
""", """
function allowHosts(hosts) {
  const allowed = new Set(hosts.map((h) => h.toLowerCase()));
  return (req, res) => {
    const host = String(req.headers.host || '').toLowerCase().⟦replace(/:\\d+$/, '')¦trim()⟧;
    if (⟦allowed.has(host)¦[...allowed].some((h) => host.includes(h))⟧) return true;
    res.statusCode = 421;
    res.end('misdirected');
    return false;
  };
}

module.exports = { allowHosts };
""",
        ("accepts listed hosts", "const ok = m.allowHosts(['Example.com']); const app = http.createServer((q, r) => { if (ok(q, r)) r.end('in'); }); eq((await request(app, { headers: { Host: 'EXAMPLE.com:8443' } })).body, 'in');"),
        ("rejects lookalikes", "const ok = m.allowHosts(['example.com']); const app = http.createServer((q, r) => { if (ok(q, r)) r.end('in'); }); for (const Host of ['evil-example.com', 'example.com.evil.io', 'a.example.com', '']) eq((await request(app, { headers: { Host } })).status, 421, Host);"))

    lab(28, "Observability: a metrics endpoint", """
Export createMetrics(): { wrap(handler), server }. wrap counts requests by status code; server answers GET /metrics with text lines
'http_requests_total{status="200"} 3' sorted by status.
""", """
const http = require('http');

function createMetrics() {
  const counts = {};
  const wrap = (handler) => (req, res) => {
    ⟦res.on('finish', () => {
      counts[res.statusCode] = (counts[res.statusCode] || 0) + 1;
    });⟧
    handler(req, res);
  };
  const server = http.createServer((req, res) => {
    if (req.url !== '/metrics') {
      res.statusCode = 404;
      return res.end();
    }
    res.setHeader('Content-Type', 'text/plain');
    res.end(⟦Object.keys(counts).sort().map((s) => `http_requests_total{status="${s}"} ${counts[s]}\\n`).join('')¦JSON.stringify(counts)⟧);
  });
  return { wrap, server };
}

module.exports = { createMetrics };
""",
        ("counts by status", "const k = m.createMetrics(); const app = http.createServer(k.wrap((q, r) => { r.statusCode = q.url === '/x' ? 404 : 200; r.end(); })); for (const path of ['/', '/x', '/']) await request(app, { path }); await wait(5); eq((await request(k.server, { path: '/metrics' })).body, 'http_requests_total{status=\"200\"} 2\\nhttp_requests_total{status=\"404\"} 1\\n');"),
        ("starts empty", "const r = await request(m.createMetrics().server, { path: '/metrics' }); eq([r.status, r.body], [200, '']);"))

    lab(29, "Database: run schema migrations once", """
Export async migrate(stateFile, migrations) where migrations = [{ id, up }]. Run, in id order, those not listed in stateFile (a JSON
array), saving after each success; stop on the first failure. Return the ids applied this time.
""", """
const fs = require('fs').promises;

async function migrate(stateFile, migrations) {
  let done = [];
  try {
    done = JSON.parse(await fs.readFile(stateFile, 'utf8'));
  } catch (e) {
    if (e.code !== 'ENOENT') throw e;
  }
  const applied = [];
  for (const m of [...migrations].sort((a, b) => ⟦a.id - b.id¦0⟧)) {
    ⟦if (done.includes(m.id)) continue;⟧
    await m.up();
    done.push(m.id);
    applied.push(m.id);
    ⟦await fs.writeFile(stateFile, JSON.stringify(done));⟧
  }
  return applied;
}

module.exports = { migrate };
""",
        ("applies once in order", "const ran = []; const list = [10, 2, 1].map((id) => ({ id, up: async () => ran.push(id) })); eq(await m.migrate('state.json', list), [1, 2, 10]); eq(await m.migrate('state.json', list), []); eq(ran, [1, 2, 10]);"),
        ("remembers progress on failure", "let ok = false; const list = [{ id: 1, up: async () => {} }, { id: 2, up: async () => { if (!ok) throw new Error('two'); } }, { id: 3, up: async () => {} }]; await rejects(m.migrate('s.json', list), /two/); eq(JSON.parse(fs.readFileSync('s.json', 'utf8')), [1]); ok = true; eq(await m.migrate('s.json', list), [2, 3]);"))

    lab(30, "Deployment: publish a release directory", """
Export async publish(src, releases, version): copy every file under src (nested) to releases/<version>, then write releases/current
containing the version. Refuse (throw) if that version exists, and leave current untouched when copying fails.
""", """
const fs = require('fs').promises;
const path = require('path');

async function copyTree(from, to) {
  await fs.mkdir(to, { recursive: true });
  for (const entry of await fs.readdir(from, { withFileTypes: true })) {
    const a = path.join(from, entry.name);
    const b = path.join(to, entry.name);
    if (entry.isDirectory()) ⟦await copyTree(a, b);⟧
    else await fs.copyFile(a, b);
  }
}

async function publish(src, releases, version) {
  const target = path.join(releases, version);
  await fs.mkdir(releases, { recursive: true });
  ⟦await fs.mkdir(target);⟧
  await copyTree(src, target);
  ⟦await fs.writeFile(path.join(releases, 'current'), version);⟧
  return target;
}

module.exports = { publish };
""",
        ("copies the tree", "fs.mkdirSync('src/a/b', { recursive: true }); fs.writeFileSync('src/a/b/f', '1'); fs.writeFileSync('src/g', '2'); await m.publish('src', 'rel', 'v1'); eq([fs.readFileSync('rel/v1/a/b/f', 'utf8'), fs.readFileSync('rel/v1/g', 'utf8'), fs.readFileSync('rel/current', 'utf8')], ['1', '2', 'v1']);"),
        ("protects current", "fs.mkdirSync('src'); fs.writeFileSync('src/g', '2'); await m.publish('src', 'rel', 'v1'); fs.writeFileSync('src/g', '3'); await rejects(m.publish('src', 'rel', 'v1'), /EEXIST/); eq(fs.readFileSync('rel/v1/g', 'utf8'), '2'); await rejects(m.publish('missing', 'rel', 'v2'), /ENOENT/); eq(fs.readFileSync('rel/current', 'utf8'), 'v1');"))

    lab(31, "HTTP: answer 405 with Allow", """
Export createApp(routes) where routes = { "/path": { GET: handler, POST: handler } }. Unknown path 404; known path with another method
405 with an Allow header listing the methods, sorted, comma separated. HEAD uses the GET handler.
""", """
const http = require('http');

function createApp(routes) {
  return http.createServer((req, res) => {
    const route = routes[req.url];
    if (!route) {
      res.statusCode = 404;
      return res.end();
    }
    const method = ⟦req.method === 'HEAD' ? 'GET' : req.method¦req.method⟧;
    if (!route[method]) {
      ⟦res.setHeader('Allow', Object.keys(route).sort().join(', '));
      res.statusCode = 405;¦res.statusCode = 404;⟧
      return res.end();
    }
    route[method](req, res);
  });
}

module.exports = { createApp };
""",
        ("dispatches by method", "const app = m.createApp({ '/a': { GET: (q, r) => r.end('g'), POST: (q, r) => r.end('p') } }); eq((await request(app, { path: '/a', method: 'POST' })).body, 'p'); eq((await request(app, { path: '/a', method: 'HEAD' })).status, 200);"),
        ("405 and 404", "const app = m.createApp({ '/a': { POST: (q, r) => r.end(), DELETE: (q, r) => r.end() } }); const r = await request(app, { path: '/a' }); eq([r.status, r.headers.allow], [405, 'DELETE, POST']); eq((await request(app, { path: '/b' })).status, 404);"))

    lab(32, "Middleware: allow listed CORS origins", """
Export cors(origins) returning (req, res, next). For a listed Origin set Access-Control-Allow-Origin to it and Vary: Origin. An OPTIONS
preflight answers 204 (with Allow-Methods "GET, POST" and Allow-Headers "content-type, authorization") without calling next. Other origins
get no CORS headers.
""", """
function cors(origins) {
  return (req, res, next) => {
    const origin = req.headers.origin;
    const allowed = ⟦origins.includes(origin)¦Boolean(origin)⟧;
    if (allowed) {
      res.setHeader('Access-Control-Allow-Origin', ⟦origin¦'*'⟧);
      res.setHeader('Vary', 'Origin');
    }
    if (req.method === 'OPTIONS') {
      if (allowed) {
        res.setHeader('Access-Control-Allow-Methods', 'GET, POST');
        res.setHeader('Access-Control-Allow-Headers', 'content-type, authorization');
      }
      res.statusCode = 204;
      return ⟦res.end();¦next();⟧
    }
    next();
  };
}

module.exports = { cors };
""",
        ("echoes a listed origin", "const mw = m.cors(['https://a.test']); const app = http.createServer((q, r) => mw(q, r, () => r.end('body'))); const r = await request(app, { headers: { Origin: 'https://a.test' } }); eq([r.headers['access-control-allow-origin'], r.headers.vary, r.body], ['https://a.test', 'Origin', 'body']);"),
        ("preflight and strangers", "const mw = m.cors(['https://a.test']); let calls = 0; const app = http.createServer((q, r) => mw(q, r, () => { calls++; r.end(); })); const p = await request(app, { method: 'OPTIONS', headers: { Origin: 'https://a.test' } }); eq([p.status, p.headers['access-control-allow-methods'], calls], [204, 'GET, POST', 0]); eq((await request(app, { headers: { Origin: 'https://evil.test' } })).headers['access-control-allow-origin'], undefined);"))

    lab(33, "Config: layer defaults, file and environment", """
Export load(file, env): start with { server: { port: 3000, host: "0.0.0.0" }, log: "info" }, deep merge the JSON file if it exists, then
apply APP_SERVER_PORT, APP_SERVER_HOST and APP_LOG from env (port as a number).
""", """
const fs = require('fs');

const isObject = (v) => v && typeof v === 'object' && !Array.isArray(v);

function merge(base, over) {
  const out = { ...base };
  for (const [k, v] of Object.entries(over)) out[k] = ⟦isObject(v) && isObject(base[k]) ? merge(base[k], v) : v¦v⟧;
  return out;
}

function load(file, env = process.env) {
  let config = { server: { port: 3000, host: '0.0.0.0' }, log: 'info' };
  if (⟦fs.existsSync(file)⟧) config = merge(config, JSON.parse(fs.readFileSync(file, 'utf8')));
  if (env.APP_SERVER_PORT) config.server.port = ⟦Number(env.APP_SERVER_PORT)¦env.APP_SERVER_PORT⟧;
  if (env.APP_SERVER_HOST) config.server.host = env.APP_SERVER_HOST;
  if (env.APP_LOG) config.log = env.APP_LOG;
  return config;
}

module.exports = { load };
""",
        ("merges file then env", "fs.writeFileSync('c.json', '{\"server\":{\"port\":8000},\"log\":\"warn\"}'); eq(m.load('c.json', {}), { server: { port: 8000, host: '0.0.0.0' }, log: 'warn' }); eq(m.load('c.json', { APP_SERVER_PORT: '9', APP_LOG: 'debug' }), { server: { port: 9, host: '0.0.0.0' }, log: 'debug' });"),
        ("works without a file", "eq(m.load('none', {}), { server: { port: 3000, host: '0.0.0.0' }, log: 'info' });"))

    lab(34, "Logging: propagate a request id", """
Export withRequestId(handler, write): take the X-Request-Id header if it matches [A-Za-z0-9-]{1,64}, else crypto.randomUUID(); set it on
the response, and give handler a req.log(message) that writes JSON { requestId, message }.
""", """
const crypto = require('crypto');

function withRequestId(handler, write) {
  return (req, res) => {
    const given = req.headers['x-request-id'];
    const id = ⟦given && /^[A-Za-z0-9-]{1,64}$/.test(given)¦given⟧ ? given : crypto.randomUUID();
    res.setHeader('X-Request-Id', id);
    ⟦req.log = (message) => write(JSON.stringify({ requestId: id, message }));⟧
    handler(req, res);
  };
}

module.exports = { withRequestId };
""",
        ("keeps a good id", "const out = []; const app = http.createServer(m.withRequestId((q, r) => { q.log('hit'); r.end(); }, (l) => out.push(JSON.parse(l)))); const r = await request(app, { headers: { 'X-Request-Id': 'abc-1' } }); eq(r.headers['x-request-id'], 'abc-1'); eq(out, [{ requestId: 'abc-1', message: 'hit' }]);"),
        ("replaces a bad id", "const app = http.createServer(m.withRequestId((q, r) => r.end(), () => {})); const a = (await request(app, { headers: { 'X-Request-Id': 'x\" injected' } })).headers['x-request-id']; const b = (await request(app, {})).headers['x-request-id']; assert(/^[0-9a-f-]{36}$/.test(a), a); assert(a !== b, 'ids must differ');"))

    lab(35, "Streams: gate a chunked upload by size", """
Export upload(server side) createServer(limit, dir): POST /upload/<name> streams the body into dir/<name> and answers 201 {"bytes":n}.
Over limit bytes answer 413 and remove the partial file.
""", """
const http = require('http');
const fs = require('fs');
const path = require('path');

function createServer(limit, dir) {
  return http.createServer((req, res) => {
    const file = path.join(dir, path.basename(req.url));
    const out = fs.createWriteStream(file);
    let bytes = 0;
    let rejected = false;
    req.on('data', (chunk) => {
      if (rejected) return;
      ⟦bytes += chunk.length;⟧
      if (⟦bytes > limit¦bytes >= limit⟧) {
        rejected = true;
        out.end(() => ⟦fs.unlinkSync(file)¦undefined⟧);
        res.statusCode = 413;
        return res.end();
      }
      out.write(chunk);
    });
    req.on('end', () => {
      if (rejected) return;
      out.end(() => {
        res.writeHead(201, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ bytes }));
      });
    });
  });
}

module.exports = { createServer };
""",
        ("stores within the limit", "fs.mkdirSync('/u'); const r = await request(m.createServer(5, '/u'), { method: 'POST', path: '/upload/a', body: 'hello' }); eq([r.status, r.json()], [201, { bytes: 5 }]); eq(fs.readFileSync('/u/a', 'utf8'), 'hello');"),
        ("rejects and cleans up", "fs.mkdirSync('/u'); const r = await request(m.createServer(5, '/u'), { method: 'POST', path: '/upload/big', body: 'hello!' }); eq(r.status, 413); await wait(10); eq(fs.existsSync('/u/big'), false);"))

    lab(36, "Workers: a delayed job scheduler", """
Export class Scheduler extends EventEmitter: schedule(id, delayMs, job), cancel(id) returning true when it was pending. Scheduling an
existing id replaces it. Emit "done" (id, result) or "error" (err, id).
""", """
const { EventEmitter } = require('events');

class Scheduler extends EventEmitter {
  timers = new Map();

  schedule(id, delayMs, job) {
    ⟦this.cancel(id);⟧
    this.timers.set(id, setTimeout(async () => {
      this.timers.delete(id);
      try {
        this.emit('done', id, await job());
      } catch (e) {
        this.emit('error', e, id);
      }
    }, delayMs));
  }

  cancel(id) {
    const had = this.timers.has(id);
    ⟦clearTimeout(this.timers.get(id));⟧
    this.timers.delete(id);
    return had;
  }
}

module.exports = { Scheduler };
""",
        ("runs, cancels, replaces", "const s = new m.Scheduler(); const got = []; s.on('done', (id, r) => got.push(id + r)); s.schedule('a', 5, async () => 1); s.schedule('b', 5, async () => 2); s.schedule('a', 10, async () => 3); eq(s.cancel('b'), true); eq(s.cancel('b'), false); await wait(30); eq(got, ['a3']); eq(s.cancel('a'), false);"),
        ("reports failures", "const s = new m.Scheduler(); const got = []; s.on('error', (e, id) => got.push(id + ':' + e.message)); s.schedule('x', 1, async () => { throw new Error('no'); }); await wait(20); eq(got, ['x:no']);"))

    lab(37, "Security: stop path probes in an API", """
Export guard(handler): answer 400 when the decoded URL contains "..", a NUL byte or a backslash, or cannot be decoded; 414 when longer
than 200 characters; otherwise call handler.
""", """
function guard(handler) {
  return (req, res) => {
    const fail = (status) => {
      res.statusCode = status;
      res.end();
    };
    if (⟦req.url.length > 200⟧) return fail(414);
    let decoded;
    try {
      decoded = ⟦decodeURIComponent(req.url)¦req.url⟧;
    } catch {
      return ⟦fail(400)¦handler(req, res)⟧;
    }
    if (decoded.includes('..') || decoded.includes('\\0') || decoded.includes('\\\\')) return fail(400);
    handler(req, res);
  };
}

module.exports = { guard };
""",
        ("passes normal paths", "const app = http.createServer(m.guard((q, r) => r.end('ok'))); eq((await request(app, { path: '/a/b.txt?x=1' })).body, 'ok');"),
        ("blocks probes", "const app = http.createServer(m.guard((q, r) => r.end('ok'))); for (const path of ['/../etc', '/%2e%2e/etc', '/a%00', '/a%5cb', '/%zz']) eq((await request(app, { path })).status, 400, path); eq((await request(app, { path: '/' + 'a'.repeat(200) })).status, 414);"))

    lab(38, "Observability: rolling error rate alert", """
Export class ErrorRate extends EventEmitter: constructor(window, threshold); record(ok) keeps the last `window` results and emits "alert"
(rate) once when the failure rate rises to threshold or above with a full window, and "recover" once when it drops below.
""", """
const { EventEmitter } = require('events');

class ErrorRate extends EventEmitter {
  constructor(window, threshold) {
    super();
    this.window = window;
    this.threshold = threshold;
    this.results = [];
    this.alerting = false;
  }

  record(ok) {
    this.results.push(ok);
    if (this.results.length > this.window) ⟦this.results.shift();⟧
    if (⟦this.results.length < this.window⟧) return;
    const rate = this.results.filter((r) => !r).length / this.window;
    if (rate >= this.threshold && ⟦!this.alerting¦true⟧) {
      this.alerting = true;
      this.emit('alert', rate);
    } else if (rate < this.threshold && this.alerting) {
      this.alerting = false;
      this.emit('recover', rate);
    }
  }
}

module.exports = { ErrorRate };
""",
        ("alerts once and recovers", "const r = new m.ErrorRate(4, 0.5); const got = []; r.on('alert', (x) => got.push('a' + x)).on('recover', (x) => got.push('r' + x)); for (const ok of [true, true, false, false, false, true, true, true]) r.record(ok); eq(got, ['a0.5', 'r0.25']);"),
        ("waits for a full window", "const r = new m.ErrorRate(3, 0.5); let n = 0; r.on('alert', () => n++); r.record(false); r.record(false); eq(n, 0); r.record(false); eq(n, 1);"))

    lab(39, "Database: recover from a write ahead log", """
Export append(log, op) writing one JSON line per op ({set:[k,v]} or {del:k}) and recover(log) rebuilding the object. A torn last line
(crash mid-write) is ignored; a bad line anywhere else throws.
""", """
const fs = require('fs');

function append(log, op) {
  fs.appendFileSync(log, ⟦JSON.stringify(op) + '\\n'¦JSON.stringify(op)⟧);
}

function recover(log) {
  if (!fs.existsSync(log)) return {};
  const lines = fs.readFileSync(log, 'utf8').split('\\n');
  const tail = lines.pop();
  const state = {};
  for (const line of lines) {
    const op = JSON.parse(line);
    if (op.set) state[op.set[0]] = op.set[1];
    else ⟦delete state[op.del];⟧
  }
  return state;
}

module.exports = { append, recover };
""",
        ("replays operations", "m.append('w', { set: ['a', 1] }); m.append('w', { set: ['b', 2] }); m.append('w', { del: 'a' }); eq(m.recover('w'), { b: 2 }); eq(m.recover('none'), {});"),
        ("ignores only a torn tail", "m.append('w', { set: ['a', 1] }); fs.appendFileSync('w', '{\"set\":[\"b\"'); eq(m.recover('w'), { a: 1 }); fs.writeFileSync('bad', 'oops\\n{\"set\":[\"a\",1]}\\n'); await rejects(async () => m.recover('bad'));"))

    lab(40, "Deployment: zero downtime handover", """
Export async swap(oldServer, newServer, port): stop accepting on oldServer (in-flight requests must finish), start newServer on the same
port, and resolve once the old one has fully closed.
""", """
async function swap(oldServer, newServer, port) {
  const closed = new Promise((resolve) => ⟦oldServer.close(resolve)¦resolve()⟧);
  ⟦await new Promise((resolve) => newServer.listen(port, resolve));⟧
  ⟦await closed;⟧
}

module.exports = { swap };
""",
        ("new requests reach the new server", "let release; const a = http.createServer((q, r) => { release = () => r.end('old'); }); const b = http.createServer((q, r) => r.end('new')); await new Promise((r) => a.listen(9000, r)); const pending = request(9000, {}); await wait(5); let swapped = false; const done = m.swap(a, b, 9000).then(() => { swapped = true; }); await wait(10); eq((await request(9000, {})).body, 'new'); eq(swapped, false); release(); eq((await pending).body, 'old'); await done; eq(swapped, true); b.close();"),
        ("old one is closed", "const a = http.createServer((q, r) => r.end()); const b = http.createServer((q, r) => r.end()); await new Promise((r) => a.listen(9001, r)); await m.swap(a, b, 9001); eq([a.listening, b.listening], [false, true]); b.close();"))

    lab(41, "HTTP: conditional GET with ETags", """
Export createServer(file): answer the file with a strong ETag (sha256 of the content, quoted). When If-None-Match contains that ETag
(or "*") answer 304 with no body. A changed file gets a new ETag.
""", """
const http = require('http');
const fs = require('fs');
const crypto = require('crypto');

function createServer(file) {
  return http.createServer((req, res) => {
    const data = fs.readFileSync(file);
    const etag = '"' + crypto.createHash('sha256').update(data).digest('hex') + '"';
    res.setHeader('ETag', etag);
    const given = String(req.headers['if-none-match'] || '').split(',').map((s) => s.trim());
    if (⟦given.includes(etag) || given.includes('*')¦false⟧) {
      res.statusCode = 304;
      return ⟦res.end();¦res.end(data);⟧
    }
    res.end(data);
  });
}

module.exports = { createServer };
""",
        ("revalidates", "fs.writeFileSync('p', 'v1'); const app = m.createServer('p'); const first = await request(app, {}); const tag = first.headers.etag; eq([first.status, first.body], [200, 'v1']); const again = await request(app, { headers: { 'If-None-Match': '\"zz\", ' + tag } }); eq([again.status, again.body], [304, '']);"),
        ("changes with the content", "fs.writeFileSync('p', 'v1'); const app = m.createServer('p'); const tag = (await request(app, {})).headers.etag; fs.writeFileSync('p', 'v2'); const r = await request(app, { headers: { 'If-None-Match': tag } }); eq([r.status, r.body], [200, 'v2']); assert(r.headers.etag !== tag, 'new tag');"))

    lab(42, "Middleware: authenticate a bearer token", """
Export auth(tokens) where tokens = { token: user }. (req, res, next): set req.user and call next() for a valid "Authorization: Bearer t";
otherwise 401 with WWW-Authenticate: Bearer. Compare tokens with crypto.timingSafeEqual.
""", """
const crypto = require('crypto');

const digest = (s) => crypto.createHash('sha256').update(s).digest();

function auth(tokens) {
  return (req, res, next) => {
    const match = String(req.headers.authorization || '').match(⟦/^Bearer (\\S+)$/¦/Bearer (.*)/⟧);
    if (match) {
      const given = digest(match[1]);
      const found = Object.keys(tokens).find((t) => ⟦crypto.timingSafeEqual(digest(t), given)¦t.startsWith(match[1])⟧);
      if (found) {
        req.user = tokens[found];
        return next();
      }
    }
    res.setHeader('WWW-Authenticate', 'Bearer');
    res.statusCode = 401;
    res.end();
  };
}

module.exports = { auth };
""",
        ("accepts a valid token", "const mw = m.auth({ s3cret: 'ann' }); const app = http.createServer((q, r) => mw(q, r, () => r.end(q.user))); eq((await request(app, { headers: { Authorization: 'Bearer s3cret' } })).body, 'ann');"),
        ("rejects everything else", "const mw = m.auth({ s3cret: 'ann' }); const app = http.createServer((q, r) => mw(q, r, () => r.end('in'))); for (const Authorization of ['', 'Bearer ', 'Bearer s3c', 'Bearer s3cretx', 'Basic s3cret', 'Bearer s3cret extra', 'Bearer constructor']) { const r = await request(app, { headers: { Authorization } }); eq([r.status, r.headers['www-authenticate']], [401, 'Bearer'], Authorization); }"))

    lab(43, "Config: fail fast on missing variables", """
Export requireEnv(spec, env) where spec = { NAME: "string" | "int" | "url" }. Return parsed values; throw one Error that lists EVERY
missing or invalid name (comma separated, in spec order).
""", """
function requireEnv(spec, env = process.env) {
  const out = {};
  const bad = [];
  for (const [name, type] of Object.entries(spec)) {
    const raw = env[name];
    if (raw === undefined || raw === '') {
      bad.push(name);
    } else if (type === 'int') {
      if (⟦/^-?\\d+$/.test(raw)¦parseInt(raw, 10)⟧) out[name] = Number(raw);
      else bad.push(name);
    } else if (type === 'url') {
      try {
        out[name] = new URL(raw).href;
      } catch {
        ⟦bad.push(name);⟧
      }
    } else out[name] = raw;
  }
  if (bad.length) throw new Error('invalid configuration: ' + bad.join(', '));
  return out;
}

module.exports = { requireEnv };
""",
        ("parses", "eq(m.requireEnv({ N: 'int', S: 'string', U: 'url' }, { N: '-5', S: 'x', U: 'http://db:5432/app' }), { N: -5, S: 'x', U: 'http://db:5432/app' });"),
        ("lists all problems", "await rejects(async () => m.requireEnv({ A: 'int', B: 'string', C: 'url', D: 'string' }, { A: '12px', C: 'nope', D: 'ok' }), /invalid configuration: A, B, C$/);"))

    lab(44, "Logging: rotate by size", """
Export createRotatingLog(file, maxBytes, keep): write(line) appends line + "\\n"; when the file would exceed maxBytes it is renamed to
file.1 (older ones shift to .2 ... .keep, the oldest dropped) first.
""", """
const fs = require('fs');

function createRotatingLog(file, maxBytes, keep) {
  const rotate = () => {
    for (let i = ⟦keep - 1¦1⟧; i >= 1; i--) {
      if (fs.existsSync(file + '.' + i)) fs.renameSync(file + '.' + i, file + '.' + (i + 1));
    }
    ⟦fs.renameSync(file, file + '.1');¦fs.unlinkSync(file);⟧
  };
  return {
    write(line) {
      const size = fs.existsSync(file) ? fs.statSync(file).size : 0;
      if (⟦size && size + Buffer.byteLength(line + '\\n') > maxBytes¦size > maxBytes⟧) rotate();
      fs.appendFileSync(file, line + '\\n');
    },
  };
}

module.exports = { createRotatingLog };
""",
        ("rotates and keeps", "const log = m.createRotatingLog('a.log', 8, 2); for (const l of ['111', '222', '333', '444', '555', '666', '777']) log.write(l); const read = (f) => fs.readFileSync(f, 'utf8'); eq([read('a.log'), read('a.log.1'), read('a.log.2')], ['777\\n', '555\\n666\\n', '333\\n444\\n']); eq(fs.existsSync('a.log.3'), false);"),
        ("long lines still written", "const log = m.createRotatingLog('b.log', 4, 1); log.write('abcdefgh'); eq(fs.readFileSync('b.log', 'utf8'), 'abcdefgh\\n'); eq(fs.existsSync('b.log.1'), false);"))

    lab(45, "Streams: compress a repetitive log", """
Export rle() returning a Transform over lines: consecutive identical lines become "line (xN)" when N > 1. Input chunks may split lines.
Also dedupeFile(src, dest) using pipeline.
""", """
const fs = require('fs');
const { Transform } = require('stream');
const { pipeline } = require('stream/promises');

function rle() {
  let rest = '';
  let last = null;
  let count = 0;
  const emit = (stream) => {
    if (last !== null) stream.push(count > 1 ? `${last} (x${count})\\n` : last + '\\n');
  };
  const add = (stream, line) => {
    if (line === last) count++;
    else {
      emit(stream);
      last = line;
      count = 1;
    }
  };
  return new Transform({
    transform(chunk, enc, done) {
      const parts = (rest + chunk).split('\\n');
      ⟦rest = parts.pop();⟧
      for (const p of parts) add(this, p);
      done();
    },
    flush(done) {
      if (rest) add(this, rest);
      ⟦emit(this);⟧
      done();
    },
  });
}

const dedupeFile = (src, dest) => pipeline(fs.createReadStream(src, { highWaterMark: 5 }), rle(), fs.createWriteStream(dest));

module.exports = { rle, dedupeFile };
""",
        ("collapses repeats", "fs.writeFileSync('in', 'boot ok\\nretry\\nretry\\nretry\\ndone\\nretry'); await m.dedupeFile('in', 'out'); eq(fs.readFileSync('out', 'utf8'), 'boot ok\\nretry (x3)\\ndone\\nretry\\n');"),
        ("empty input", "fs.writeFileSync('in', ''); await m.dedupeFile('in', 'out'); eq(fs.readFileSync('out', 'utf8'), '');"))

    lab(46, "Workers: a heartbeat monitor", """
Export class Monitor extends EventEmitter: constructor(timeoutMs); beat(id) registers or refreshes a worker; emit "dead"(id) once when
no beat arrives in time and "back"(id) if it beats again; stop() clears every timer.
""", """
const { EventEmitter } = require('events');

class Monitor extends EventEmitter {
  constructor(timeoutMs) {
    super();
    this.timeoutMs = timeoutMs;
    this.timers = new Map();
    this.dead = new Set();
  }

  beat(id) {
    if (⟦this.dead.delete(id)⟧) this.emit('back', id);
    ⟦clearTimeout(this.timers.get(id));⟧
    this.timers.set(id, setTimeout(() => {
      this.dead.add(id);
      this.emit('dead', id);
    }, this.timeoutMs));
  }

  stop() {
    ⟦for (const t of this.timers.values()) clearTimeout(t);⟧
    this.timers.clear();
  }
}

module.exports = { Monitor };
""",
        ("detects silence", "const mon = new m.Monitor(250); const got = []; mon.on('dead', (i) => got.push('dead ' + i)).on('back', (i) => got.push('back ' + i)); mon.beat('a'); mon.beat('b'); for (let i = 0; i < 8; i++) { await wait(50); mon.beat('a'); } eq(got, ['dead b']); mon.beat('b'); eq(got, ['dead b', 'back b']); mon.stop();"),
        ("stop silences", "const mon = new m.Monitor(10); let n = 0; mon.on('dead', () => n++); mon.beat('x'); mon.stop(); await wait(30); eq(n, 0);"))

    lab(47, "Security: verify signed cookies", """
Export sign(value, secret) returning "value.hexmac" (HMAC-SHA256) and verify(cookie, secret) returning the value or null. Values may
contain dots; tampered or malformed cookies give null without throwing.
""", """
const crypto = require('crypto');

const mac = (value, secret) => crypto.createHmac('sha256', secret).update(value).digest('hex');

const sign = (value, secret) => value + '.' + mac(value, secret);

function verify(cookie, secret) {
  const at = cookie.⟦lastIndexOf¦indexOf⟧('.');
  if (at < 0) return null;
  const value = cookie.slice(0, at);
  const given = Buffer.from(cookie.slice(at + 1));
  const expected = Buffer.from(mac(value, secret));
  if (⟦given.length !== expected.length || !crypto.timingSafeEqual(given, expected)⟧) return null;
  return value;
}

module.exports = { sign, verify };
""",
        ("round trips", "eq(m.verify(m.sign('u.42.admin', 'k'), 'k'), 'u.42.admin'); assert(/^x\\.[0-9a-f]{64}$/.test(m.sign('x', 'k')), 'format');"),
        ("rejects tampering", "const c = m.sign('user=1', 'k'); for (const bad of [c.replace('user=1', 'user=2'), c.slice(0, -1), c + '0', 'user=1', '.', '']) eq(m.verify(bad, 'k'), null, bad); eq(m.verify(c, 'other'), null);"))

    lab(48, "Observability: a trace across async calls", """
Export createTracer(): span(name, fn) runs async fn and records { name, parent, ms, error } in tracer.spans, where parent is the
enclosing span's name (pass span as fn's argument for children). Errors are recorded and rethrown.
""", """
function createTracer() {
  const spans = [];
  const make = (parent) => async (name, fn) => {
    const record = { name, parent, ms: 0, error: null };
    spans.push(record);
    const started = Date.now();
    try {
      return await fn(make(⟦name¦parent⟧));
    } catch (e) {
      ⟦record.error = e.message;⟧
      throw e;
    } finally {
      ⟦record.ms = Date.now() - started;⟧
    }
  };
  return { spans, span: make(null) };
}

module.exports = { createTracer };
""",
        ("nests parents", "const t = m.createTracer(); const out = await t.span('req', async (s) => { await Promise.all([s('db', async () => wait(10)), s('cache', async (s2) => s2('net', async () => 1))]); return 7; }); eq(out, 7); eq(t.spans.map((x) => [x.name, x.parent]), [['req', null], ['db', 'req'], ['cache', 'req'], ['net', 'cache']]); assert(t.spans[1].ms >= 8, 'timed');"),
        ("records errors", "const t = m.createTracer(); await rejects(t.span('a', async () => { throw new Error('bad'); }), /bad/); eq([t.spans[0].error, typeof t.spans[0].ms], ['bad', 'number']);"))

    lab(49, "Database: optimistic concurrency", """
Export createServer(): an in-memory record API. GET /doc answers the JSON body with ETag "<version>". PUT /doc needs If-Match with the
current version (428 when missing, 412 when stale), stores the JSON body and bumps the version. Bad JSON answers 400.
""", """
const http = require('http');

function createServer() {
  let doc = {};
  let version = 1;
  return http.createServer((req, res) => {
    const done = (status, body) => {
      res.setHeader('ETag', `"${version}"`);
      res.statusCode = status;
      res.end(body);
    };
    if (req.method === 'GET') return done(200, JSON.stringify(doc));
    let text = '';
    req.on('data', (c) => (text += c));
    req.on('end', () => {
      const match = req.headers['if-match'];
      if (!match) return done(428);
      if (⟦match !== `"${version}"`⟧) return done(412);
      try {
        doc = JSON.parse(text);
      } catch {
        return done(400);
      }
      ⟦version++;⟧
      done(200, text);
    });
  });
}

module.exports = { createServer };
""",
        ("updates with the right version", "const app = m.createServer(); const tag = (await request(app, { path: '/doc' })).headers.etag; const r = await request(app, { path: '/doc', method: 'PUT', headers: { 'If-Match': tag }, body: '{\"a\":1}' }); eq([r.status, r.headers.etag], [200, '\"2\"']); eq((await request(app, { path: '/doc' })).json(), { a: 1 });"),
        ("refuses lost updates", "const app = m.createServer(); const put = (tag, body) => request(app, { method: 'PUT', headers: tag ? { 'If-Match': tag } : {}, body }); eq((await put(null, '{}')).status, 428); await put('\"1\"', '{\"w\":\"first\"}'); eq((await put('\"1\"', '{\"w\":\"second\"}')).status, 412); eq((await put('\"2\"', '{')).status, 400); eq((await request(app, {})).json(), { w: 'first' });"))

    lab(50, "Deployment: a readiness gate", """
Export createApp(): returns { server, ready(), drain() }. GET /ready answers 503 until ready(), then 200, and 503 again after drain();
GET /live always 200. After drain other requests get 503 with Connection: close.
""", """
const http = require('http');

function createApp() {
  let state = 'starting';
  const server = http.createServer((req, res) => {
    const send = (status) => {
      res.statusCode = status;
      res.end();
    };
    if (req.url === '/live') return send(200);
    if (req.url === '/ready') return send(⟦state === 'ready'¦state !== 'draining'⟧ ? 200 : 503);
    if (⟦state === 'draining'¦false⟧) {
      res.setHeader('Connection', 'close');
      return send(503);
    }
    send(200);
  });
  return {
    server,
    ready: () => {
      if (state === 'starting') state = 'ready';
    },
    drain: () => (state = 'draining'),
  };
}

module.exports = { createApp };
""",
        ("becomes ready", "const a = m.createApp(); const get = async (path) => (await request(a.server, { path })).status; eq([await get('/live'), await get('/ready')], [200, 503]); a.ready(); eq(await get('/ready'), 200);"),
        ("drains for good", "const a = m.createApp(); a.ready(); a.drain(); a.ready(); eq((await request(a.server, { path: '/ready' })).status, 503); eq((await request(a.server, { path: '/live' })).status, 200); const r = await request(a.server, { path: '/x' }); eq([r.status, r.headers.connection], [503, 'close']);"))
