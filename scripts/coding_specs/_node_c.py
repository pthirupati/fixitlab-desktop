"""Node labs 051-075."""


def add(lab):
    lab(51, "HTTP: negotiate the response type", """
Export createServer(items): answer JSON by default, or CSV ("name,qty" header then rows) when Accept asks for text/csv. An Accept that
allows neither (and not */*) answers 406.
""", """
const http = require('http');

function createServer(items) {
  return http.createServer((req, res) => {
    const accept = req.headers.accept || '*/*';
    if (accept.includes('text/csv')) {
      res.setHeader('Content-Type', 'text/csv');
      return res.end(['name,qty', ...items.map((i) => `${i.name},${i.qty}`)].join('\\n'));
    }
    if (⟦accept.includes('application/json') || accept.includes('*/*')¦true⟧) {
      res.setHeader('Content-Type', 'application/json');
      return res.end(JSON.stringify(items));
    }
    res.statusCode = 406;
    res.end();
  });
}

module.exports = { createServer };
""",
        ("json and csv", "const app = m.createServer([{ name: 'a', qty: 2 }]); eq((await request(app, {})).json(), [{ name: 'a', qty: 2 }]); const r = await request(app, { headers: { Accept: 'text/csv' } }); eq([r.headers['content-type'], r.body], ['text/csv', 'name,qty\\na,2']);"),
        ("406", "eq((await request(m.createServer([]), { headers: { Accept: 'image/png' } })).status, 406);"))

    lab(52, "Middleware: collect the JSON body", """
Export jsonBody(limit) returning (req, res, next). Buffer the body, set req.body to the parsed JSON ({} when empty) and call next().
Bad JSON answers 400, more than limit bytes 413; next must not run then.
""", """
function jsonBody(limit) {
  return (req, res, next) => {
    let text = '';
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      text += chunk;
    });
    req.on('end', () => {
      const fail = (status) => {
        res.statusCode = status;
        res.end();
      };
      if (⟦size > limit⟧) return fail(413);
      try {
        req.body = ⟦text ? JSON.parse(text) : {}¦JSON.parse(text)⟧;
      } catch {
        return ⟦fail(400)¦next()⟧;
      }
      next();
    });
  };
}

module.exports = { jsonBody };
""",
        ("parses", "const mw = m.jsonBody(100); const app = http.createServer((q, r) => mw(q, r, () => r.end(JSON.stringify(q.body)))); eq((await request(app, { method: 'POST', body: '{\"a\":[1]}' })).json(), { a: [1] }); eq((await request(app, {})).json(), {});"),
        ("refuses", "const mw = m.jsonBody(10); let n = 0; const app = http.createServer((q, r) => mw(q, r, () => { n++; r.end(); })); eq((await request(app, { method: 'POST', body: '{oops' })).status, 400); eq((await request(app, { method: 'POST', body: '{\"k\":\"0123456789\"}' })).status, 413); eq(n, 0);"))

    lab(53, "Config: reload on change", """
Export class Config extends EventEmitter: constructor(file) loads JSON; reload() re-reads it. Emit "change"(newValue, oldValue) only when
the content differs. An unreadable or invalid file keeps the old value and emits "error"(err).
""", """
const fs = require('fs');
const { EventEmitter } = require('events');

class Config extends EventEmitter {
  constructor(file) {
    super();
    this.file = file;
    this.value = JSON.parse(fs.readFileSync(file, 'utf8'));
  }

  reload() {
    let next;
    try {
      next = JSON.parse(fs.readFileSync(this.file, 'utf8'));
    } catch (e) {
      ⟦return this.emit('error', e);⟧
    }
    if (⟦JSON.stringify(next) === JSON.stringify(this.value)¦next === this.value⟧) return;
    const old = this.value;
    this.value = next;
    this.emit('change', next, old);
  }
}

module.exports = { Config };
""",
        ("emits only real changes", "fs.writeFileSync('c', '{\"a\":1}'); const c = new m.Config('c'); const got = []; c.on('change', (n, o) => got.push([o.a, n.a])); c.reload(); fs.writeFileSync('c', '{ \"a\": 1 }'); c.reload(); fs.writeFileSync('c', '{\"a\":2}'); c.reload(); eq(got, [[1, 2]]);"),
        ("keeps the last good value", "fs.writeFileSync('c', '{\"a\":1}'); const c = new m.Config('c'); let errors = 0; c.on('error', () => errors++); fs.writeFileSync('c', '{'); c.reload(); fs.unlinkSync('c'); c.reload(); eq([c.value, errors], [{ a: 1 }, 2]);"))

    lab(54, "Logging: buffer writes and flush", """
Export class BufferedLog: constructor(file, size); log(line) keeps lines in memory and appends them in one write when `size` lines are
buffered; flush() writes the rest (no write when empty); close() flushes and then log() throws.
""", """
const fs = require('fs');

class BufferedLog {
  constructor(file, size) {
    this.file = file;
    this.size = size;
    this.lines = [];
    this.closed = false;
  }

  log(line) {
    ⟦if (this.closed) throw new Error('log is closed');⟧
    this.lines.push(line);
    if (⟦this.lines.length >= this.size¦this.lines.length > this.size⟧) this.flush();
  }

  flush() {
    if (!this.lines.length) return;
    fs.appendFileSync(this.file, this.lines.map((l) => l + '\\n').join(''));
    ⟦this.lines = [];⟧
  }

  close() {
    ⟦this.flush();⟧
    this.closed = true;
  }
}

module.exports = { BufferedLog };
""",
        ("writes in batches", "const l = new m.BufferedLog('f', 3); l.log('a'); l.log('b'); eq(fs.existsSync('f'), false); l.log('c'); eq(fs.readFileSync('f', 'utf8'), 'a\\nb\\nc\\n'); l.log('d'); l.flush(); l.flush(); eq(fs.readFileSync('f', 'utf8'), 'a\\nb\\nc\\nd\\n');"),
        ("close flushes", "const l = new m.BufferedLog('g', 10); l.log('z'); l.close(); eq(fs.readFileSync('g', 'utf8'), 'z\\n'); await rejects(async () => l.log('late'), /closed/);"))

    lab(55, "Streams: throttle concurrency over a stream", """
Export async mapStream(readable, limit, fn): call async fn on every chunk (objects), at most `limit` in flight, and resolve with results
in input order. Reject on the first failure.
""", """
async function mapStream(readable, limit, fn) {
  const results = [];
  const running = new Set();
  let index = 0;
  for await (const item of readable) {
    const at = index++;
    const task = fn(item).then((r) => {
      ⟦results[at] = r;¦results.push(r);⟧
      running.delete(task);
    });
    running.add(task);
    if (⟦running.size >= limit¦running.size > limit⟧) await Promise.race(running);
  }
  ⟦await Promise.all(running);⟧
  return results;
}

module.exports = { mapStream };
""",
        ("keeps order and limit", "let live = 0, peak = 0; const out = await m.mapStream(stream.Readable.from([30, 1, 10, 2, 1]), 2, async (ms) => { peak = Math.max(peak, ++live); await wait(ms); live--; return ms; }); eq([out, peak], [[30, 1, 10, 2, 1], 2]);"),
        ("fails", "await rejects(m.mapStream(stream.Readable.from([1, 2, 3]), 3, async (n) => { if (n === 3) throw new Error('three'); await wait(2); return n; }), /three/);"))

    lab(56, "Workers: retry failed jobs", """
Export class RetryQueue extends EventEmitter: add(job, attempts) runs async job, retrying until it succeeds or attempts are used; emit
"retry"(n), then "done"(result) or "dead"(err). add returns a promise that always resolves.
""", """
const { EventEmitter } = require('events');

class RetryQueue extends EventEmitter {
  async add(job, attempts = 3) {
    for (let n = 1; n <= attempts; n++) {
      try {
        const result = await job(n);
        this.emit('done', result);
        ⟦return;⟧
      } catch (e) {
        if (⟦n === attempts⟧) this.emit('dead', e);
        else this.emit('retry', n);
      }
    }
  }
}

module.exports = { RetryQueue };
""",
        ("retries then succeeds", "const q = new m.RetryQueue(); const got = []; q.on('retry', (n) => got.push('r' + n)).on('done', (v) => got.push(v)).on('dead', () => got.push('dead')); await q.add(async (n) => { if (n < 3) throw new Error(); return 'ok' + n; }, 5); eq(got, ['r1', 'r2', 'ok3']);"),
        ("gives up", "const q = new m.RetryQueue(); const got = []; let calls = 0; q.on('retry', () => got.push('r')).on('dead', (e) => got.push(e.message)); await q.add(async () => { calls++; throw new Error('nope'); }, 2); eq([got, calls], [['r', 'nope'], 2]);"))

    lab(57, "Security: hash and verify passwords", """
Export hash(password) returning "salt$digest" (16 random bytes hex, then 1000 rounds of HMAC-SHA256 keyed by the salt) and
verify(password, stored) using timingSafeEqual. Two hashes of one password must differ.
""", """
const crypto = require('crypto');

function digest(password, salt) {
  let out = password;
  for (let i = 0; i < 1000; i++) out = crypto.createHmac('sha256', salt).update(out).digest('hex');
  return out;
}

function hash(password) {
  const salt = ⟦crypto.randomBytes(16).toString('hex')¦'static'⟧;
  return salt + '$' + digest(password, salt);
}

function verify(password, stored) {
  const [salt, expected] = String(stored).split('$');
  if (!salt || !expected) return false;
  const a = Buffer.from(digest(password, salt));
  const b = Buffer.from(expected);
  return ⟦a.length === b.length && crypto.timingSafeEqual(a, b)¦a.toString().startsWith(b.toString())⟧;
}

module.exports = { hash, verify };
""",
        ("verifies", "const h = m.hash('hunter2'); assert(/^[0-9a-f]{32}\\$[0-9a-f]{64}$/.test(h), h); eq(m.verify('hunter2', h), true); eq(m.verify('hunter3', h), false);"),
        ("salted and strict", "assert(m.hash('a') !== m.hash('a'), 'salts must differ'); const h = m.hash('a'); for (const bad of [h.slice(0, -2), 'abc', '', h.split('$')[0] + '$']) eq(m.verify('a', bad), false, bad);"))

    lab(58, "Observability: capture unhandled errors", """
Export install(proc, report): on "uncaughtException" and "unhandledRejection" report { type, message } and set proc.exitCode = 1; after an
uncaughtException also call proc.exit(1) on the next tick so the report is flushed. Non-Error reasons use String(reason).
""", """
function install(proc, report) {
  const handle = (type, reason) => {
    report({ type, message: ⟦reason instanceof Error ? reason.message : String(reason)¦reason.message⟧ });
    proc.exitCode = 1;
  };
  proc.on('uncaughtException', (e) => {
    handle('uncaughtException', e);
    ⟦setImmediate(() => proc.exit(1));¦proc.exit(1);⟧
  });
  proc.on('unhandledRejection', (r) => handle('unhandledRejection', r));
}

module.exports = { install };
""",
        ("reports both", "const p = new events(); const got = []; const exits = []; p.exit = (c) => exits.push(c); m.install(p, (x) => got.push(x)); p.emit('unhandledRejection', 'timeout'); eq([got, p.exitCode, exits], [[{ type: 'unhandledRejection', message: 'timeout' }], 1, []]);"),
        ("exits after flushing", "const p = new events(); const order = []; p.exit = (c) => order.push('exit' + c); m.install(p, () => order.push('report')); p.emit('uncaughtException', new Error('x')); order.push('sync'); await wait(5); eq(order, ['report', 'sync', 'exit1']); p.emit('unhandledRejection', null); eq(order.length, 4);"))

    lab(59, "Database: an index over a log file", """
Export async buildIndex(file) returning a Map from the "user" of each JSON line to the line numbers (1 based) where it appears, reading
the file as a stream. Skip blank and unparsable lines.
""", """
const fs = require('fs');

async function buildIndex(file) {
  const index = new Map();
  let rest = '';
  let number = 0;
  const add = (line) => {
    number++;
    try {
      const { user } = JSON.parse(line);
      if (user === undefined) return;
      if (!index.has(user)) index.set(user, []);
      index.get(user).push(number);
    } catch {
      // not JSON
    }
  };
  for await (const chunk of fs.createReadStream(file, { encoding: 'utf8', highWaterMark: 16 })) {
    const lines = (⟦rest + chunk¦chunk⟧).split('\\n');
    rest = lines.pop();
    lines.forEach(add);
  }
  if (rest) ⟦add(rest);⟧
  return index;
}

module.exports = { buildIndex };
""",
        ("indexes users", "fs.writeFileSync('l', '{\"user\":\"ann\"}\\n{\"user\":\"bob\",\"x\":\"a long field here\"}\\n{\"user\":\"ann\"}'); eq([...(await m.buildIndex('l'))], [['ann', [1, 3]], ['bob', [2]]]);"),
        ("skips junk", "fs.writeFileSync('l', 'junk\\n\\n{\"other\":1}\\n{\"user\":\"z\"}\\n'); eq([...(await m.buildIndex('l'))], [['z', [4]]]);"))

    lab(60, "Deployment: validate a manifest", """
Export async verify(dir, manifest) where manifest = { "relative/path": sha256hex }. Resolve { missing: [], changed: [], extra: [] } (each
sorted) comparing all files under dir, recursively.
""", """
const fs = require('fs').promises;
const path = require('path');
const crypto = require('crypto');

async function walk(dir, prefix = '') {
  const out = [];
  for (const e of await fs.readdir(path.join(dir, prefix), { withFileTypes: true })) {
    const rel = path.join(prefix, e.name);
    if (e.isDirectory()) out.push(...(⟦await walk(dir, rel)¦[]⟧));
    else out.push(rel);
  }
  return out;
}

async function verify(dir, manifest) {
  const files = await walk(dir);
  const changed = [];
  for (const f of files.filter((x) => x in manifest)) {
    const hex = crypto.createHash('sha256').update(await fs.readFile(path.join(dir, f))).digest('hex');
    if (⟦hex !== manifest[f]⟧) changed.push(f);
  }
  return {
    missing: Object.keys(manifest).filter((f) => ⟦!files.includes(f)¦false⟧).sort(),
    changed: changed.sort(),
    extra: files.filter((f) => !(f in manifest)).sort(),
  };
}

module.exports = { verify };
""",
        ("finds differences", "const h = (s) => crypto.createHash('sha256').update(s).digest('hex'); fs.mkdirSync('d/lib', { recursive: true }); fs.writeFileSync('d/a', 'A'); fs.writeFileSync('d/lib/b', 'B!'); fs.writeFileSync('d/lib/z', 'Z'); eq(await m.verify('d', { a: h('A'), 'lib/b': h('B'), gone: h('x') }), { missing: ['gone'], changed: ['lib/b'], extra: ['lib/z'] });"),
        ("clean tree", "fs.mkdirSync('d'); eq(await m.verify('d', {}), { missing: [], changed: [], extra: [] });"))

    lab(61, "HTTP: call an upstream with a timeout", """
Export getJson(port, path, timeoutMs) using http.request. Resolve the parsed body for 2xx; reject with "status N" otherwise, "timeout"
(and destroy the request) when no response arrives in time, and the parse error for bad JSON.
""", """
const http = require('http');

function getJson(port, path, timeoutMs) {
  return new Promise((resolve, reject) => {
    const req = http.request({ port, path }, (res) => {
      let text = '';
      res.on('data', (c) => (text += c));
      res.on('end', () => {
        ⟦clearTimeout(timer);⟧
        if (⟦res.statusCode < 200 || res.statusCode >= 300⟧) return reject(new Error('status ' + res.statusCode));
        try {
          resolve(JSON.parse(text));
        } catch (e) {
          reject(e);
        }
      });
    });
    const timer = setTimeout(() => {
      ⟦req.destroy();
      reject(new Error('timeout'));⟧
    }, timeoutMs);
    req.on('error', reject);
    req.end();
  });
}

module.exports = { getJson };
""",
        ("reads JSON and statuses", "const s = http.createServer((q, r) => { r.statusCode = q.url === '/bad' ? 503 : 200; r.end(q.url === '/junk' ? '<html>' : '{\"ok\":1}'); }); await new Promise((r) => s.listen(7001, r)); eq(await m.getJson(7001, '/', 100), { ok: 1 }); await rejects(m.getJson(7001, '/bad', 100), /status 503/); await rejects(m.getJson(7001, '/junk', 100), /JSON|token|unexpected/i); await rejects(m.getJson(7999, '/', 100), /ECONNREFUSED/); s.close();"),
        ("times out", "const s = http.createServer(() => {}); await new Promise((r) => s.listen(7002, r)); const t = Date.now(); await rejects(m.getJson(7002, '/', 30), /timeout/); assert(Date.now() - t < 500, 'slow'); s.close();"))

    lab(62, "Middleware: cache GET responses", """
Export cache(ttlMs, now) returning (req, res, next). Cache the body of 200 GET responses by URL for ttlMs (use now() for time) and serve
it with header X-Cache: HIT without calling next; otherwise X-Cache: MISS. Never cache other methods or statuses.
""", """
function cache(ttlMs, now = Date.now) {
  const store = new Map();
  return (req, res, next) => {
    if (req.method !== 'GET') return next();
    const hit = store.get(req.url);
    if (hit && ⟦now() - hit.at < ttlMs¦true⟧) {
      res.setHeader('X-Cache', 'HIT');
      return res.end(hit.body);
    }
    res.setHeader('X-Cache', 'MISS');
    const end = res.end.bind(res);
    res.end = (body) => {
      if (⟦res.statusCode === 200⟧) store.set(req.url, { body, at: now() });
      return end(body);
    };
    next();
  };
}

module.exports = { cache };
""",
        ("hits until expiry", "let t = 0, n = 0; const mw = m.cache(100, () => t); const app = http.createServer((q, r) => mw(q, r, () => r.end('v' + ++n))); const get = async (o) => { const r = await request(app, o || {}); return [r.body, r.headers['x-cache']]; }; eq(await get(), ['v1', 'MISS']); t = 99; eq(await get(), ['v1', 'HIT']); t = 100; eq(await get(), ['v2', 'MISS']); eq(await get({ path: '/b' }), ['v3', 'MISS']);"),
        ("only successful GETs", "let n = 0; const mw = m.cache(1000); const app = http.createServer((q, r) => mw(q, r, () => { n++; r.statusCode = q.url === '/e' ? 500 : 200; r.end('x'); })); await request(app, { path: '/e' }); await request(app, { path: '/e' }); await request(app, { method: 'POST' }); await request(app, { method: 'POST' }); eq(n, 4);"))

    lab(63, "Config: substitute variables", """
Export expand(template, env): replace ${NAME} and ${NAME:-default}. A missing variable without default throws "missing NAME". $${x}
stays a literal ${x}. Also expandFile(src, dest, env).
""", """
const fs = require('fs');

function expand(template, env) {
  return template.replace(/\\$(\\$?)\\{(\\w+)(?::-([^}]*))?\\}/g, (all, escaped, name, fallback) => {
    ⟦if (escaped) return all.slice(1);⟧
    if (⟦env[name] !== undefined && env[name] !== ''¦env[name]⟧) return env[name];
    ⟦if (fallback !== undefined) return fallback;⟧
    throw new Error('missing ' + name);
  });
}

function expandFile(src, dest, env) {
  fs.writeFileSync(dest, expand(fs.readFileSync(src, 'utf8'), env));
}

module.exports = { expand, expandFile };
""",
        ("expands", "eq(m.expand('h=${H} p=${P:-80} e=${E:-} lit=$${H}', { H: 'db' }), 'h=db p=80 e= lit=${H}');"),
        ("fails before writing", "fs.writeFileSync('t', '${A} ${B}'); await rejects(async () => m.expandFile('t', 'o', { A: '1' }), /missing B/); eq(fs.existsSync('o'), false); m.expandFile('t', 'o', { A: '1', B: '$&' }); eq(fs.readFileSync('o', 'utf8'), '1 $&');"))

    lab(64, "Logging: an access log line", """
Export accessLog(handler, write): after each response write 'METHOD /path STATUS BYTES' where path excludes the query string (it may hold
secrets) and BYTES is the UTF-8 byte length of the body passed to res.end.
""", """
function accessLog(handler, write) {
  return (req, res) => {
    let bytes = 0;
    const end = res.end.bind(res);
    res.end = (body) => {
      bytes = body ? ⟦Buffer.byteLength(body)¦body.length⟧ : 0;
      const out = end(body);
      ⟦write(`${req.method} ${req.url.split('?')[0]} ${res.statusCode} ${bytes}`);¦write(`${req.method} ${req.url} ${res.statusCode} ${bytes}`);⟧
      return out;
    };
    handler(req, res);
  };
}

module.exports = { accessLog };
""",
        ("logs without the query", "const out = []; const app = http.createServer(m.accessLog((q, r) => r.end('ok'), (l) => out.push(l))); await request(app, { path: '/login?token=abc' }); eq(out, ['GET /login 200 2']);"),
        ("counts bytes", "const out = []; const app = http.createServer(m.accessLog((q, r) => { r.statusCode = 404; r.end(q.method === 'PUT' ? '' : 'héllo'); }, (l) => out.push(l))); await request(app, {}); await request(app, { method: 'PUT' }); eq(out, ['GET / 404 6', 'PUT / 404 0']);"))

    lab(65, "Streams: checksum while copying", """
Export async copyWithHash(src, dest): stream the file once, writing dest and computing its sha256; resolve { bytes, sha256 }. When src is
missing reject and do not leave dest behind.
""", """
const fs = require('fs');
const crypto = require('crypto');
const { Transform } = require('stream');
const { pipeline } = require('stream/promises');

async function copyWithHash(src, dest) {
  ⟦await fs.promises.access(src);⟧
  const hash = crypto.createHash('sha256');
  let bytes = 0;
  const tap = new Transform({
    transform(chunk, enc, done) {
      ⟦hash.update(chunk);⟧
      bytes += chunk.length;
      done(null, chunk);
    },
  });
  await pipeline(fs.createReadStream(src, { highWaterMark: 4 }), tap, fs.createWriteStream(dest));
  return { bytes, sha256: hash.digest('hex') };
}

module.exports = { copyWithHash };
""",
        ("copies and hashes", "const text = 'abcdefghijklmnop-é'; fs.writeFileSync('s', text); eq(await m.copyWithHash('s', 'd'), { bytes: Buffer.byteLength(text), sha256: crypto.createHash('sha256').update(text).digest('hex') }); eq(fs.readFileSync('d', 'utf8'), text);"),
        ("missing source", "await rejects(m.copyWithHash('nope', 'd2'), /ENOENT/); eq(fs.existsSync('d2'), false);"))

    lab(66, "Workers: round robin with sticky keys", """
Export class Balancer: constructor(workers); pick(key) returns the worker for key: without a key, round robin; with a key, the same worker
every time. remove(worker) drops it and reassigns its keys; with no workers pick returns null.
""", """
class Balancer {
  constructor(workers) {
    this.workers = [...workers];
    this.turn = 0;
    this.sticky = new Map();
  }

  pick(key) {
    if (!this.workers.length) return null;
    if (key !== undefined && this.sticky.has(key)) return this.sticky.get(key);
    const worker = this.workers[this.turn++ % this.workers.length];
    if (key !== undefined) ⟦this.sticky.set(key, worker);⟧
    return worker;
  }

  remove(worker) {
    this.workers = this.workers.filter((w) => w !== worker);
    ⟦for (const [k, w] of this.sticky) if (w === worker) this.sticky.delete(k);⟧
  }
}

module.exports = { Balancer };
""",
        ("rotates and sticks", "const b = new m.Balancer(['a', 'b', 'c']); eq([b.pick(), b.pick(), b.pick(), b.pick()], ['a', 'b', 'c', 'a']); const w = b.pick('u1'); b.pick(); b.pick('u2'); eq([b.pick('u1'), b.pick('u1')], [w, w]);"),
        ("reassigns", "const b = new m.Balancer(['a', 'b']); eq(b.pick('k'), 'a'); b.remove('a'); eq(b.pick('k'), 'b'); b.remove('b'); eq(b.pick('k'), null); eq(b.pick(), null);"))

    lab(67, "Security: refuse unsafe redirects", """
Export createServer(allowed): GET /go?to=URL answers 302 Location for a relative path starting with a single "/", or an https URL whose
host is in allowed; anything else 400. //host and backslash tricks must be refused.
""", """
const http = require('http');

function createServer(allowed) {
  const safe = (to) => {
    if (⟦!to || to.includes('\\\\')¦!to⟧) return false;
    if (to.startsWith('/')) return ⟦!to.startsWith('//')¦true⟧;
    try {
      const url = new URL(to);
      return url.protocol === 'https:' && ⟦allowed.includes(url.hostname)¦allowed.some((h) => to.includes(h))⟧;
    } catch {
      return false;
    }
  };
  return http.createServer((req, res) => {
    const to = new URL(req.url, 'http://localhost').searchParams.get('to');
    if (!safe(to)) {
      res.statusCode = 400;
      return res.end();
    }
    res.writeHead(302, { Location: to });
    res.end();
  });
}

module.exports = { createServer };
""",
        ("redirects safe targets", "const app = m.createServer(['ok.test']); for (const to of ['/home', 'https://ok.test/a']) { const r = await request(app, { path: '/go?to=' + encodeURIComponent(to) }); eq([r.status, r.headers.location], [302, to]); }"),
        ("refuses the rest", "const app = m.createServer(['ok.test']); for (const to of ['', '//evil.test', '/\\\\evil.test', 'http://ok.test/', 'https://evil.test/?ok.test', 'https://ok.test.evil.test/', 'https://ok.test@evil.test/', 'javascript:alert(1)', 'home']) eq((await request(app, { path: '/go?to=' + encodeURIComponent(to) })).status, 400, to);"))

    lab(68, "Observability: latency percentiles", """
Export class Latency: observe(ms); percentile(p) using the nearest-rank method (null when empty); toLines() returns
["p50 N","p95 N","p99 N","count N"].
""", """
class Latency {
  values = [];

  observe(ms) {
    this.values.push(ms);
  }

  percentile(p) {
    if (!this.values.length) return null;
    const sorted = [...this.values].sort(⟦(a, b) => a - b¦undefined⟧);
    return sorted[⟦Math.max(1, Math.ceil((p / 100) * sorted.length)) - 1¦Math.floor((p / 100) * sorted.length)⟧];
  }

  toLines() {
    return [...[50, 95, 99].map((p) => `p${p} ${this.percentile(p)}`), 'count ' + this.values.length];
  }
}

module.exports = { Latency };
""",
        ("nearest rank", "const l = new m.Latency(); [100, 9, 20, 3].forEach((v) => l.observe(v)); eq([l.percentile(50), l.percentile(75), l.percentile(100), l.percentile(0)], [9, 20, 100, 3]);"),
        ("summary", "const l = new m.Latency(); eq(l.percentile(50), null); for (let i = 1; i <= 100; i++) l.observe(i); eq(l.toLines(), ['p50 50', 'p95 95', 'p99 99', 'count 100']);"))

    lab(69, "Database: batch inserts", """
Export class Batcher: constructor(insertMany, size, waitMs); add(row) returns a promise that resolves when its batch is stored. Flush when
size rows are waiting or waitMs after the first. A failed batch rejects all of its rows.
""", """
class Batcher {
  constructor(insertMany, size, waitMs) {
    this.insertMany = insertMany;
    this.size = size;
    this.waitMs = waitMs;
    this.rows = [];
  }

  add(row) {
    return new Promise((resolve, reject) => {
      this.rows.push({ row, resolve, reject });
      if (this.rows.length >= this.size) this.flush();
      else if (this.rows.length === 1) this.timer = setTimeout(() => this.flush(), this.waitMs);
    });
  }

  async flush() {
    ⟦clearTimeout(this.timer);⟧
    const batch = this.rows;
    ⟦this.rows = [];⟧
    if (!batch.length) return;
    try {
      await this.insertMany(batch.map((b) => b.row));
      batch.forEach((b) => b.resolve());
    } catch (e) {
      ⟦batch.forEach((b) => b.reject(e));⟧
    }
  }
}

module.exports = { Batcher };
""",
        ("flushes by size and time", "const calls = []; const b = new m.Batcher(async (r) => calls.push(r), 3, 20); await Promise.all([1, 2, 3, 4].map((n) => b.add(n))); eq(calls, [[1, 2, 3], [4]]);"),
        ("timer restarts per batch and errors reach callers", "const calls = []; const b = new m.Batcher(async (r) => { calls.push(r); if (r.includes('bad')) throw new Error('db'); }, 2, 30); const a = b.add('bad'), c = b.add('x'); await rejects(a, /db/); await rejects(c, /db/); const t = Date.now(); await b.add('y'); assert(Date.now() - t >= 25, 'waited'); eq(calls, [['bad', 'x'], ['y']]);"))

    lab(70, "Deployment: blue green switch", """
Export createRouter(backends) where backends = { blue: handler, green: handler }: { server, switchTo(name, check) }. Requests go to the
active backend (blue first). switchTo awaits check(handler) and changes only if it resolves true; unknown names throw.
""", """
const http = require('http');

function createRouter(backends) {
  let active = 'blue';
  const server = http.createServer((req, res) => backends[active](req, res));
  async function switchTo(name, check) {
    ⟦if (!backends[name]) throw new Error('unknown backend ' + name);⟧
    const healthy = await check(backends[name]);
    if (⟦healthy === true¦true⟧) ⟦active = name;⟧
    return active;
  }
  return { server, switchTo, active: () => active };
}

module.exports = { createRouter };
""",
        ("switches when healthy", "const r = m.createRouter({ blue: (q, s) => s.end('blue'), green: (q, s) => s.end('green') }); eq((await request(r.server, {})).body, 'blue'); eq(await r.switchTo('green', async () => true), 'green'); eq((await request(r.server, {})).body, 'green');"),
        ("stays when not", "const r = m.createRouter({ blue: (q, s) => s.end('blue'), green: (q, s) => s.end('green') }); eq(await r.switchTo('green', async () => false), 'blue'); await rejects(r.switchTo('green', async () => { throw new Error('probe'); }), /probe/); await rejects(r.switchTo('red', async () => true), /unknown backend/); eq((await request(r.server, {})).body, 'blue');"))

    lab(71, "HTTP: paginate with a Link header", """
Export createServer(items): GET /items?page=N&size=M answers that slice (page from 1, size default 10, max 50) with X-Total-Count and a
Link header '</items?page=2&size=10>; rel="next"' (and rel="prev"), comma separated, omitted when there is none.
""", """
const http = require('http');

function createServer(items) {
  return http.createServer((req, res) => {
    const q = new URL(req.url, 'http://localhost').searchParams;
    const page = Math.max(1, Number(q.get('page')) || 1);
    const size = ⟦Math.min(50, Math.max(1, Number(q.get('size')) || 10))¦Number(q.get('size')) || 10⟧;
    const link = (p, rel) => `</items?page=${p}&size=${size}>; rel="${rel}"`;
    const links = [];
    if (⟦page * size < items.length¦true⟧) links.push(link(page + 1, 'next'));
    if (page > 1) links.push(link(page - 1, 'prev'));
    if (links.length) res.setHeader('Link', links.join(', '));
    res.setHeader('X-Total-Count', items.length);
    res.end(JSON.stringify(items.slice(⟦(page - 1) * size¦page * size⟧, page * size)));
  });
}

module.exports = { createServer };
""",
        ("pages", "const app = m.createServer([1, 2, 3, 4, 5]); const r = await request(app, { path: '/items?page=2&size=2' }); eq(r.json(), [3, 4]); eq([r.headers.link, String(r.headers['x-total-count'])], ['</items?page=3&size=2>; rel=\"next\", </items?page=1&size=2>; rel=\"prev\"', '5']);"),
        ("bounds", "const app = m.createServer(Array.from({ length: 80 }, (_, i) => i)); eq((await request(app, { path: '/items?size=999' })).json().length, 50); const one = await request(m.createServer([1, 2]), { path: '/items' }); eq([one.json(), one.headers.link], [[1, 2], undefined]);"))

    lab(72, "Middleware: limit request concurrency", """
Export limitConcurrency(max) returning (req, res, next): at most max requests in progress; extra ones get 503 with Retry-After: 1. A slot
is freed when the response finishes.
""", """
function limitConcurrency(max) {
  let active = 0;
  return (req, res, next) => {
    if (⟦active >= max¦active > max⟧) {
      res.writeHead(503, { 'Retry-After': '1' });
      return res.end();
    }
    active++;
    ⟦res.on('finish', () => active--);⟧
    next();
  };
}

module.exports = { limitConcurrency };
""",
        ("sheds load", "const mw = m.limitConcurrency(2); const held = []; const app = http.createServer((q, r) => mw(q, r, () => held.push(r))); const a = request(app, {}), b = request(app, {}); await wait(5); const c = await request(app, {}); eq([c.status, c.headers['retry-after'], held.length], [503, '1', 2]); held.forEach((r) => r.end('ok')); eq((await a).body + (await b).body, 'okok');"),
        ("frees slots", "const mw = m.limitConcurrency(1); const app = http.createServer((q, r) => mw(q, r, () => r.end('ok'))); for (let i = 0; i < 3; i++) { eq((await request(app, {})).status, 200); await wait(2); }"))

    lab(73, "Config: secrets from mounted files", """
Export resolveSecrets(env): for every NAME_FILE variable set NAME to the file's content with the trailing newline removed. Having both
NAME and NAME_FILE is an error; an unreadable file is an error naming NAME_FILE. Return a new object.
""", """
const fs = require('fs');

function resolveSecrets(env) {
  const out = { ...env };
  for (const [key, file] of Object.entries(env)) {
    if (!key.endsWith('_FILE')) continue;
    const name = key.slice(0, -5);
    ⟦if (env[name] !== undefined) throw new Error('both ' + name + ' and ' + key + ' are set');⟧
    try {
      out[name] = fs.readFileSync(file, 'utf8').replace(⟦/\\r?\\n$/¦/\\s/g⟧, '');
    } catch (e) {
      throw new Error(⟦key + ': ' + e.message¦e.message⟧);
    }
  }
  return out;
}

module.exports = { resolveSecrets };
""",
        ("reads files", "fs.writeFileSync('/tmp/pw', 'pass word\\n'); const env = { DB_PASS_FILE: '/tmp/pw', A: '1' }; const out = m.resolveSecrets(env); eq([out.DB_PASS, out.A, env.DB_PASS], ['pass word', '1', undefined]);"),
        ("errors", "fs.writeFileSync('/tmp/pw', 'x'); await rejects(async () => m.resolveSecrets({ K: 'a', K_FILE: '/tmp/pw' }), /both K and K_FILE/); await rejects(async () => m.resolveSecrets({ T_FILE: '/nope' }), /T_FILE/);"))

    lab(74, "Logging: deduplicate error storms", """
Export createDeduper(write, windowMs): error(message) writes it the first time; repeats within the window are only counted, and when the
window ends write "message (repeated N times)" if N > 0. flush() ends all windows now.
""", """
function createDeduper(write, windowMs) {
  const open = new Map();
  const close = (message) => {
    const entry = open.get(message);
    clearTimeout(entry.timer);
    ⟦open.delete(message);⟧
    if (⟦entry.count > 0⟧) write(`${message} (repeated ${entry.count} times)`);
  };
  return {
    error(message) {
      const entry = open.get(message);
      if (entry) return void ⟦entry.count++¦0⟧;
      write(message);
      open.set(message, { count: 0, timer: setTimeout(() => close(message), windowMs) });
    },
    flush() {
      for (const message of [...open.keys()]) close(message);
    },
  };
}

module.exports = { createDeduper };
""",
        ("collapses a storm", "const out = []; const d = m.createDeduper((l) => out.push(l), 20); for (let i = 0; i < 5; i++) d.error('db down'); d.error('other'); eq(out, ['db down', 'other']); await wait(40); eq(out, ['db down', 'other', 'db down (repeated 4 times)']); d.error('db down'); eq(out.length, 4); d.flush();"),
        ("flush", "const out = []; const d = m.createDeduper((l) => out.push(l), 5000); d.error('a'); d.error('a'); d.flush(); d.flush(); eq(out, ['a', 'a (repeated 1 times)']);"))

    lab(75, "Streams: merge sorted log files", """
Export async merge(files, dest): each file has lines "timestamp message" already sorted by timestamp. Write one file with all lines in
timestamp order (stable: earlier file first on ties).
""", """
const fs = require('fs').promises;

async function merge(files, dest) {
  const sources = await Promise.all(files.map(async (f) => (await fs.readFile(f, 'utf8')).split('\\n').filter(Boolean)));
  const time = (line) => Number(line.split(' ')[0]);
  const heads = sources.map(() => 0);
  const out = [];
  for (;;) {
    let best = -1;
    sources.forEach((lines, i) => {
      if (heads[i] < lines.length && (best < 0 || ⟦time(lines[heads[i]]) < time(sources[best][heads[best]])¦lines[heads[i]] < sources[best][heads[best]]⟧)) best = i;
    });
    if (best < 0) break;
    out.push(sources[best][heads[best]]);
    ⟦heads[best] += 1;¦heads[best] += 2;⟧
  }
  await fs.writeFile(dest, out.map((l) => l + '\\n').join(''));
  return out.length;
}

module.exports = { merge };
""",
        ("merges numerically", "fs.writeFileSync('a', '5 a1\\n100 a2\\n'); fs.writeFileSync('b', '20 b1\\n101 b2'); eq(await m.merge(['a', 'b'], 'o'), 4); eq(fs.readFileSync('o', 'utf8'), '5 a1\\n20 b1\\n100 a2\\n101 b2\\n');"),
        ("ties and empties", "fs.writeFileSync('a', '7 z\\n'); fs.writeFileSync('b', '7 a\\n'); fs.writeFileSync('c', ''); await m.merge(['a', 'b', 'c'], 'o'); eq(fs.readFileSync('o', 'utf8'), '7 z\\n7 a\\n');"))
