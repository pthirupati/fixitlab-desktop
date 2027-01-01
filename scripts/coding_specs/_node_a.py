"""Node labs 001-025."""


def add(lab):
    lab(1, "HTTP: answer two routes", """
Export createApp() returning an http.Server. GET / answers 200 text/plain "ok"; GET /health answers 200 application/json
{"status":"up"}; anything else 404 "not found".
""", """
const http = require('http');

function createApp() {
  return http.createServer((req, res) => {
    ⟦if (req.method === 'GET' && req.url === '/') {
      res.writeHead(200, { 'Content-Type': 'text/plain' });
      return res.end('ok');
    }
    if (req.method === 'GET' && req.url === '/health') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      return res.end(JSON.stringify({ status: 'up' }));
    }
    res.statusCode = 404;
    res.end('not found');⟧
  });
}

module.exports = { createApp };
""",
        ("root and health", "const app = m.createApp(); const a = await request(app, {}); eq([a.status, a.body, a.headers['content-type']], [200, 'ok', 'text/plain']); eq((await request(app, { path: '/health' })).json(), { status: 'up' });"),
        ("unknown", "const app = m.createApp(); eq((await request(app, { path: '/x' })).status, 404); eq((await request(app, { method: 'POST' })).status, 404);"))

    lab(2, "Middleware: run a chain with next()", """
Export createServer(middlewares): an http.Server that runs (req, res, next) functions in order. next() continues, next(err) or a throw
answers 500 {"error": message}, and running past the last one answers 404.
""", """
const http = require('http');

function createServer(middlewares) {
  return http.createServer((req, res) => {
    let i = 0;
    const next = (err) => {
      if (err) {
        res.statusCode = 500;
        return res.end(JSON.stringify({ error: err.message }));
      }
      const fn = middlewares[i++];
      ⟦if (!fn) {
        res.statusCode = 404;
        return res.end();
      }
      try {
        fn(req, res, next);
      } catch (e) {
        next(e);
      }¦fn(req, res, next);⟧
    };
    next();
  });
}

module.exports = { createServer };
""",
        ("runs in order", "const app = m.createServer([(q, r, n) => { q.seen = 'a'; n(); }, (q, r) => r.end(q.seen + 'b')]); eq((await request(app, {})).body, 'ab');"),
        ("errors and fall-through", "const boom = m.createServer([() => { throw new Error('bad'); }]); const r = await request(boom, {}); eq([r.status, r.json()], [500, { error: 'bad' }]); eq((await request(m.createServer([(q, s, n) => n()]), {})).status, 404); eq((await request(m.createServer([(q, s, n) => n(new Error('x'))]), {})).status, 500);"))

    lab(3, "Config: read the environment", """
Export loadConfig(env) returning { port, host, debug }: PORT (default 3000) must be an integer 1..65535 else throw Error mentioning
PORT; HOST defaults to "0.0.0.0"; DEBUG is true only for "1" or "true".
""", """
function loadConfig(env = process.env) {
  const port = env.PORT === undefined ? 3000 : Number(env.PORT);
  ⟦if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('PORT must be 1..65535');⟧
  return { port, host: env.HOST || '0.0.0.0', debug: ⟦env.DEBUG === '1' || env.DEBUG === 'true'¦Boolean(env.DEBUG)⟧ };
}

module.exports = { loadConfig };
""",
        ("defaults", "eq(m.loadConfig({}), { port: 3000, host: '0.0.0.0', debug: false }); process.env.PORT = '8080'; eq(m.loadConfig().port, 8080);"),
        ("validates", "for (const PORT of ['0', '70000', 'abc', '1.5']) await rejects(async () => m.loadConfig({ PORT }), /PORT/); eq(m.loadConfig({ DEBUG: 'false' }).debug, false); eq(m.loadConfig({ DEBUG: '1' }).debug, true);"))

    lab(4, "Logging: append structured lines to a file", """
Export log(file, level, message, fields) that appends one JSON line {level, message, ...fields} to file, creating parent folders; and
readErrors(file) returning the parsed lines with level "error" ([] when the file does not exist).
""", """
const fs = require('fs');
const path = require('path');

function log(file, level, message, fields = {}) {
  ⟦fs.mkdirSync(path.dirname(file), { recursive: true });⟧
  ⟦fs.appendFileSync(file, JSON.stringify({ level, message, ...fields }) + '\\n');¦fs.writeFileSync(file, JSON.stringify({ level, message, ...fields }));⟧
}

function readErrors(file) {
  ⟦if (!fs.existsSync(file)) return [];⟧
  return fs.readFileSync(file, 'utf8').split('\\n').filter(Boolean).map((l) => JSON.parse(l)).filter((e) => e.level === 'error');
}

module.exports = { log, readErrors };
""",
        ("appends and filters", "m.log('logs/app/a.log', 'info', 'up'); m.log('logs/app/a.log', 'error', 'db down', { code: 7 }); eq(fs.readFileSync('logs/app/a.log', 'utf8').split('\\n').length, 3); eq(m.readErrors('logs/app/a.log'), [{ level: 'error', message: 'db down', code: 7 }]);"),
        ("missing file", "eq(m.readErrors('/nope.log'), []);"))

    lab(5, "Streams: an upper-casing transform", """
Export upper() returning a Transform that upper-cases its input, and copyUpper(src, dest) that streams file src through it into file
dest, returning a promise (reject for a missing src).
""", """
const fs = require('fs');
const { Transform } = require('stream');
const { pipeline } = require('stream/promises');

function upper() {
  return new Transform({
    transform(chunk, encoding, callback) {
      ⟦callback(null, chunk.toString().toUpperCase());⟧
    },
  });
}

function copyUpper(src, dest) {
  return ⟦pipeline(fs.createReadStream(src), upper(), fs.createWriteStream(dest))¦Promise.resolve()⟧;
}

module.exports = { upper, copyUpper };
""",
        ("copies a file", "fs.writeFileSync('in.txt', 'hello\\nworld'); await m.copyUpper('in.txt', 'out.txt'); eq(fs.readFileSync('out.txt', 'utf8'), 'HELLO\\nWORLD');"),
        ("transform and missing source", "const t = m.upper(); const got = []; t.on('data', (c) => got.push(String(c))); t.end('abc'); await events.once(t, 'end'); eq(got.join(''), 'ABC'); await rejects(m.copyUpper('missing', 'x'), /ENOENT/);"))

    lab(6, "Workers: a job queue with events", """
Export class Queue extends EventEmitter: push(job) stores an async function; run(concurrency) executes all with at most `concurrency`
at once, emitting "done" (result) or "failed" (error) per job, and resolves when all have finished.
""", """
const { EventEmitter } = require('events');

class Queue extends EventEmitter {
  jobs = [];

  push(job) {
    this.jobs.push(job);
  }

  async run(concurrency) {
    const worker = async () => {
      while (this.jobs.length) {
        const job = this.jobs.shift();
        ⟦try {
          this.emit('done', await job());
        } catch (e) {
          this.emit('failed', e);
        }¦this.emit('done', await job());⟧
      }
    };
    await Promise.all(Array.from({ length: ⟦concurrency¦this.jobs.length⟧ }, worker));
  }
}

module.exports = { Queue };
""",
        ("limits concurrency", "const q = new m.Queue(); let live = 0, peak = 0; for (let i = 0; i < 6; i++) q.push(async () => { peak = Math.max(peak, ++live); await wait(5); live--; return i; }); const got = []; q.on('done', (x) => got.push(x)); await q.run(2); eq(peak, 2); eq(got.sort(), [0, 1, 2, 3, 4, 5]);"),
        ("failures do not stop the queue", "const q = new m.Queue(); q.push(async () => { throw new Error('x'); }); q.push(async () => 'ok'); const got = []; q.on('failed', (e) => got.push(e.message)).on('done', (v) => got.push(v)); await q.run(1); eq(got, ['x', 'ok']);"))

    lab(7, "Security: serve files without path traversal", """
Export createServer(root): GET /files/<name> returns the file under root (200), 404 when missing, and 403 when the decoded path leaves
root.
""", """
const http = require('http');
const fs = require('fs');
const path = require('path');

function createServer(root) {
  const base = path.resolve(root);
  return http.createServer((req, res) => {
    const name = decodeURIComponent(req.url.replace('/files/', ''));
    const file = path.resolve(base, name);
    ⟦if (!file.startsWith(base + path.sep)) {
      res.statusCode = 403;
      return res.end('forbidden');
    }⟧
    fs.readFile(file, (err, data) => {
      if (err) res.statusCode = 404;
      res.end(err ? 'missing' : data);
    });
  });
}

module.exports = { createServer };
""",
        ("serves inside root", "fs.mkdirSync('/srv/pub/css', { recursive: true }); fs.writeFileSync('/srv/pub/css/a.css', 'body{}'); const app = m.createServer('/srv/pub'); eq((await request(app, { path: '/files/css/a.css' })).body, 'body{}'); eq((await request(app, { path: '/files/no' })).status, 404);"),
        ("blocks escapes", "fs.mkdirSync('/srv/pub', { recursive: true }); fs.mkdirSync('/srv/public-secret'); fs.writeFileSync('/srv/secret', 's'); fs.writeFileSync('/srv/public-secret/k', 'k'); const app = m.createServer('/srv/pub'); for (const p of ['/files/../secret', '/files/%2e%2e%2fsecret', '/files/%2Fsrv%2Fsecret', '/files/../public-secret/k']) eq((await request(app, { path: p })).status, 403, p);"))

    lab(8, "Testing: write a test for an HTTP handler", """
Export async function testHealth(server, { request, assert }). It must fail unless GET /health answers 200 with a JSON body whose ok is
true, and POST /health answers 405. The checks run your test against a correct server and broken ones.
""", """
async function testHealth(server, { request, assert }) {
  ⟦const get = await request(server, { path: '/health' });
  assert(get.status === 200, 'GET status');
  assert(get.json().ok === true, 'body.ok');
  const post = await request(server, { path: '/health', method: 'POST' });
  assert(post.status === 405, 'POST status');⟧
}

module.exports = { testHealth };
""",
        ("passes a good server, catches a wrong body", "const make = (status, body, post) => http.createServer((q, r) => { r.statusCode = q.method === 'GET' ? status : post; r.end(body); }); const tools = { request, assert }; await m.testHealth(make(200, '{\"ok\":true}', 405), tools); await rejects(m.testHealth(make(200, '{\"ok\":false}', 405), tools));"),
        ("catches wrong statuses", "const make = (status, post) => http.createServer((q, r) => { r.statusCode = q.method === 'GET' ? status : post; r.end('{\"ok\":true}'); }); const tools = { request, assert }; await rejects(m.testHealth(make(500, 405), tools)); await rejects(m.testHealth(make(200, 200), tools));"))

    lab(9, "Database: back up a JSON store to disk", """
Export backup(dbFile, dir) copying dbFile to dir/<basename>.<n>.bak where n is one more than the highest existing number, returning the
new path; and restore(backupFile, dbFile) which first checks the backup parses as JSON (throw otherwise, leaving dbFile alone).
""", """
const fs = require('fs');
const path = require('path');

async function backup(dbFile, dir) {
  await fs.promises.mkdir(dir, { recursive: true });
  const base = path.basename(dbFile);
  const numbers = (await fs.promises.readdir(dir))
    .filter((f) => f.startsWith(base + '.') && f.endsWith('.bak'))
    .map((f) => Number(f.slice(base.length + 1, -4)));
  const target = path.join(dir, base + '.' + ⟦(Math.max(0, ...numbers) + 1)¦(numbers.length)⟧ + '.bak');
  ⟦await fs.promises.copyFile(dbFile, target);⟧
  return target;
}

async function restore(backupFile, dbFile) {
  const text = await fs.promises.readFile(backupFile, 'utf8');
  ⟦JSON.parse(text);⟧
  await fs.promises.writeFile(dbFile, text);
}

module.exports = { backup, restore };
""",
        ("numbers backups", "fs.writeFileSync('db.json', '{\"a\":1}'); eq(await m.backup('db.json', 'bk'), 'bk/db.json.1.bak'); eq(await m.backup('db.json', 'bk'), 'bk/db.json.2.bak'); fs.unlinkSync('bk/db.json.1.bak'); eq(await m.backup('db.json', 'bk'), 'bk/db.json.3.bak'); eq(fs.readFileSync('bk/db.json.3.bak', 'utf8'), '{\"a\":1}');"),
        ("restores only valid backups", "fs.writeFileSync('db.json', '{\"v\":2}'); fs.writeFileSync('bad.bak', '{\"v\":'); await rejects(m.restore('bad.bak', 'db.json')); eq(fs.readFileSync('db.json', 'utf8'), '{\"v\":2}'); fs.writeFileSync('ok.bak', '{\"v\":1}'); await m.restore('ok.bak', 'db.json'); eq(fs.readFileSync('db.json', 'utf8'), '{\"v\":1}');"))

    lab(10, "Deployment: shut down gracefully", """
Export start(server, proc) listening on port 8080 and, on proc "SIGTERM", closing the server (in-flight requests finish) and then calling
proc.exit(0). Resolve once listening.
""", """
function start(server, proc) {
  proc.once('SIGTERM', () => {
    ⟦server.close(() => proc.exit(0));¦proc.exit(0);⟧
  });
  return new Promise((resolve) => ⟦server.listen(8080, () => resolve(server))¦resolve(server)⟧);
}

module.exports = { start };
""",
        ("listens", "const server = http.createServer((q, r) => r.end('x')); const proc = new events(); proc.exit = () => {}; await m.start(server, proc); eq(server.listening, true); eq(server.address().port, 8080); server.close();"),
        ("waits for requests before exiting", "const order = []; let release; const server = http.createServer((q, r) => { release = () => r.end('done'); }); const proc = new events(); proc.exit = (c) => order.push('exit ' + c); await m.start(server, proc); const pending = request(8080, {}).then((r) => order.push(r.body), (e) => order.push(e.code)); await wait(5); proc.emit('SIGTERM'); await wait(5); eq(order, []); release(); await pending; await wait(20); eq(order.sort(), ['done', 'exit 0']); eq(server.listening, false);"))

    lab(11, "HTTP: match route parameters", """
Export createApp(users): GET /users/:id answers the user object as JSON or 404; the query string must not break matching.
""", """
const http = require('http');

function createApp(users) {
  return http.createServer((req, res) => {
    const { pathname } = new URL(req.url, 'http://localhost');
    const match = pathname.match(⟦/^\\/users\\/([^/]+)$/¦/^\\/users\\/(.*)/⟧);
    const user = match && ⟦users[decodeURIComponent(match[1])]¦users[match[1]]⟧;
    if (!user) {
      res.statusCode = 404;
      return res.end('{}');
    }
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify(user));
  });
}

module.exports = { createApp };
""",
        ("finds a user", "const app = m.createApp({ 'a b': { n: 1 } }); eq((await request(app, { path: '/users/a%20b?x=1' })).json(), { n: 1 });"),
        ("rejects other paths", "const app = m.createApp({ '1': { n: 1 }, '1/x': { n: 2 } }); eq((await request(app, { path: '/users/1/x' })).status, 404); eq((await request(app, { path: '/users/9' })).status, 404);"))

    lab(12, "Middleware: the onion model", """
Export compose(list) of async (ctx, next) functions returning async (ctx) => ctx. Code after await next() runs on the way out; calling
next() twice must reject with "next() called twice".
""", """
function compose(list) {
  return async (ctx) => {
    let last = -1;
    const run = async (i) => {
      ⟦if (i <= last) throw new Error('next() called twice');
      last = i;⟧
      if (i < list.length) ⟦await list[i](ctx, () => run(i + 1));¦list[i](ctx, () => run(i + 1));⟧
    };
    await run(0);
    return ctx;
  };
}

module.exports = { compose };
""",
        ("wraps the next one", "const out = []; const mw = (n) => async (c, next) => { out.push('>' + n); await wait(1); await next(); out.push('<' + n); }; await m.compose([mw(1), mw(2)])({}); eq(out, ['>1', '>2', '<2', '<1']);"),
        ("double next and errors", "await rejects(m.compose([async (c, n) => { await n(); await n(); }])({}), /called twice/); await rejects(m.compose([async (c, n) => { await n(); }, async () => { throw new Error('deep'); }])({}), /deep/);"))

    lab(13, "Config: feature flags from a file", """
Export loadFlags(file) reading JSON { name: boolean or "on"/"off" } into { name: boolean }. A missing file gives {}, anything else invalid
(bad JSON, other values) throws an Error naming the file.
""", """
const fs = require('fs');

function loadFlags(file) {
  let text;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch (e) {
    ⟦if (e.code === 'ENOENT') return {};
    throw e;¦return {};⟧
  }
  const out = {};
  try {
    for (const [name, value] of Object.entries(JSON.parse(text))) {
      ⟦if (value !== true && value !== false && value !== 'on' && value !== 'off') throw new Error('bad value for ' + name);⟧
      out[name] = ⟦value === true || value === 'on'¦Boolean(value)⟧;
    }
  } catch (e) {
    throw new Error(file + ': ' + e.message);
  }
  return out;
}

module.exports = { loadFlags };
""",
        ("reads flags", "fs.writeFileSync('flags.json', '{\"a\":true,\"b\":\"off\",\"c\":\"on\"}'); eq(m.loadFlags('flags.json'), { a: true, b: false, c: true }); eq(m.loadFlags('none.json'), {});"),
        ("reports bad files", "fs.writeFileSync('x.json', '{\"a\":\"yes\"}'); await rejects(async () => m.loadFlags('x.json'), /x\\.json/); fs.writeFileSync('y.json', '{'); await rejects(async () => m.loadFlags('y.json'), /y\\.json/); fs.mkdirSync('dir'); await rejects(async () => m.loadFlags('dir'), /EISDIR/);"))

    lab(14, "Logging: a level filtered logger", """
Export createLogger(stream, level) with methods debug, info, warn, error that write "LEVEL message\\n" to the writable stream only at or
above the level, and setLevel(level) which throws for an unknown level.
""", """
const LEVELS = ['debug', 'info', 'warn', 'error'];

function createLogger(stream, level = 'info') {
  let min = LEVELS.indexOf(level);
  const logger = {
    setLevel(next) {
      ⟦if (!LEVELS.includes(next)) throw new Error('unknown level ' + next);⟧
      min = LEVELS.indexOf(next);
    },
  };
  LEVELS.forEach((name, i) => {
    logger[name] = (message) => {
      if (⟦i >= min¦i > min⟧) ⟦stream.write(name.toUpperCase() + ' ' + message + '\\n');⟧
    };
  });
  return logger;
}

module.exports = { createLogger };
""",
        ("filters by level", "const out = []; const s = new stream.Writable({ write(c, e, cb) { out.push(String(c)); cb(); } }); const log = m.createLogger(s, 'warn'); log.info('a'); log.warn('b'); log.error('c'); await wait(5); eq(out.join(''), 'WARN b\\nERROR c\\n');"),
        ("level can change", "const out = []; const s = { write: (x) => out.push(x) }; const log = m.createLogger(s); log.debug('x'); log.setLevel('debug'); log.debug('y'); eq(out, ['DEBUG y\\n']); await rejects(async () => log.setLevel('loud'), /loud/);"))

    lab(15, "Streams: split chunks into lines", """
Export lines() returning a Transform (readableObjectMode) that emits one string per line whatever the chunk boundaries, strips "\\r",
and emits a last line without a newline.
""", """
const { Transform } = require('stream');

function lines() {
  let rest = '';
  return new Transform({
    readableObjectMode: true,
    transform(chunk, enc, done) {
      const parts = (rest + chunk.toString()).split('\\n');
      ⟦rest = parts.pop();⟧
      for (const p of parts) this.push(p.replace(/\\r$/, ''));
      done();
    },
    flush(done) {
      ⟦if (rest) this.push(rest.replace(/\\r$/, ''));⟧
      done();
    },
  });
}

module.exports = { lines };
""",
        ("joins split lines", "const t = m.lines(); const got = []; t.on('data', (l) => got.push(l)); t.write('ab'); t.write('c\\r\\nde'); t.write('f\\n\\ng'); t.end(); await events.once(t, 'end'); eq(got, ['abc', 'def', '', 'g']);"),
        ("works in a pipeline", "const got = []; await require('stream/promises').pipeline(stream.Readable.from(['1\\n2', '\\n3\\n']), m.lines(), new stream.Writable({ objectMode: true, write(l, e, cb) { got.push(l); cb(); } })); eq(got, ['1', '2', '3']);"))

    lab(16, "Workers: a priority job queue", """
Export class PriorityQueue extends EventEmitter: add(job, priority) emits "added"; next() removes and returns the highest priority job
(first in wins among equals), or null. A worker created with work(handler) processes jobs as they are added, one at a time.
""", """
const { EventEmitter } = require('events');

class PriorityQueue extends EventEmitter {
  items = [];
  seq = 0;

  add(job, priority = 0) {
    this.items.push({ job, priority, seq: this.seq++ });
    ⟦this.items.sort((a, b) => b.priority - a.priority || a.seq - b.seq);⟧
    this.emit('added');
  }

  next() {
    return ⟦this.items.length ? this.items.shift().job : null¦this.items.length ? this.items.pop().job : null⟧;
  }

  work(handler) {
    let busy = false;
    const drain = async () => {
      ⟦if (busy) return;
      busy = true;⟧
      let job;
      while ((job = this.next()) !== null) await handler(job);
      busy = false;
    };
    this.on('added', drain);
  }
}

module.exports = { PriorityQueue };
""",
        ("highest first, stable", "const q = new m.PriorityQueue(); q.add('a', 1); q.add('b', 5); q.add('c', 1); q.add('d', 5); eq([q.next(), q.next(), q.next(), q.next(), q.next()], ['b', 'd', 'a', 'c', null]);"),
        ("one job at a time", "const q = new m.PriorityQueue(); let live = 0, peak = 0; const done = []; q.work(async (j) => { peak = Math.max(peak, ++live); await wait(3); live--; done.push(j); }); q.add(1); q.add(2); q.add(3); await wait(250); eq([done, peak], [[1, 2, 3], 1]);"))

    lab(17, "Security: resolve upload paths safely", """
Export saveUpload(root, name, data) returning a promise of the saved path. Reject (Error "bad name") names that are empty, contain
a path separator or "..", or start with "."; never overwrite an existing file (reject with code EEXIST).
""", """
const fs = require('fs');
const path = require('path');

async function saveUpload(root, name, data) {
  ⟦if (!name || name !== path.basename(name) || name.includes('\\\\') || name.startsWith('.')) throw new Error('bad name');⟧
  const file = path.join(root, name);
  await fs.promises.writeFile(file, data, ⟦{ flag: 'wx' }¦{}⟧);
  return file;
}

module.exports = { saveUpload };
""",
        ("saves", "fs.mkdirSync('/up'); eq(await m.saveUpload('/up', 'a.txt', 'hi'), '/up/a.txt'); eq(fs.readFileSync('/up/a.txt', 'utf8'), 'hi');"),
        ("refuses traversal and overwrite", "fs.mkdirSync('/up'); for (const n of ['', '..', '../x', 'a/b', '.env', 'a\\\\b']) await rejects(m.saveUpload('/up', n, 'x'), /bad name/); await m.saveUpload('/up', 'k', '1'); await rejects(m.saveUpload('/up', 'k', '2'), /EEXIST/); eq(fs.readFileSync('/up/k', 'utf8'), '1');"))

    lab(18, "Observability: time every request", """
Export instrument(handler, record) returning a new request handler that calls record({ method, url, status, ms }) exactly once when the
response finishes, including when the handler answers asynchronously.
""", """
function instrument(handler, record) {
  return (req, res) => {
    const started = Date.now();
    ⟦res.on('finish', () => {
      record({ method: req.method, url: req.url, status: res.statusCode, ms: Date.now() - started });
    });⟧
    handler(req, res);
  };
}

module.exports = { instrument };
""",
        ("records after the response", "const got = []; const app = http.createServer(m.instrument((q, r) => setTimeout(() => { r.statusCode = 201; r.end('x'); }, 15), (e) => got.push(e))); await request(app, { path: '/a', method: 'POST' }); await wait(5); eq(got.length, 1); eq([got[0].method, got[0].url, got[0].status], ['POST', '/a', 201]); assert(got[0].ms >= 10, 'measured ' + got[0].ms);"),
        ("once per request", "const got = []; const app = http.createServer(m.instrument((q, r) => r.end(), (e) => got.push(e.url))); await request(app, { path: '/1' }); await request(app, { path: '/2' }); await wait(5); eq(got, ['/1', '/2']);"))

    lab(19, "Database: a file backed key value store", """
Export class Store(file) with async get(key), set(key, value) and delete(key), persisted as JSON. Writes must be atomic (write file +
".tmp", then rename) and concurrent sets must not lose updates.
""", """
const fs = require('fs').promises;

class Store {
  constructor(file) {
    this.file = file;
    this.queue = Promise.resolve();
  }

  async read() {
    try {
      return JSON.parse(await fs.readFile(this.file, 'utf8'));
    } catch (e) {
      ⟦if (e.code !== 'ENOENT') throw e;⟧
      return {};
    }
  }

  update(change) {
    const run = async () => {
      const data = await this.read();
      change(data);
      ⟦await fs.writeFile(this.file + '.tmp', JSON.stringify(data));
      await fs.rename(this.file + '.tmp', this.file);¦await fs.writeFile(this.file, JSON.stringify(data));⟧
    };
    ⟦this.queue = this.queue.then(run);
    return this.queue;¦return run();⟧
  }

  async get(key) { return (await this.read())[key]; }
  set(key, value) { return this.update((d) => { d[key] = value; }); }
  delete(key) { return this.update((d) => { delete d[key]; }); }
}

module.exports = { Store };
""",
        ("keeps concurrent writes", "const s = new m.Store('s.json'); await Promise.all([s.set('a', 1), s.set('b', 2), s.set('c', 3)]); eq(JSON.parse(fs.readFileSync('s.json', 'utf8')), { a: 1, b: 2, c: 3 }); await s.delete('b'); eq(await s.get('b'), undefined); eq(await new m.Store('s.json').get('c'), 3);"),
        ("renames into place", "const names = []; const real = fs.promises.rename; fs.promises.rename = (a, b) => { names.push(a + '>' + b); return real(a, b); }; const s = new m.Store('k.json'); await s.set('x', 1); eq(names, ['k.json.tmp>k.json']); fs.writeFileSync('bad.json', '{'); await rejects(new m.Store('bad.json').get('x'));"))

    lab(20, "Deployment: aggregate health checks", """
Export healthServer(checks, timeoutMs) where checks = { name: async () => any }. GET /ready answers 200 {"status":"up","checks":{...}}
when all resolve, else 503 with "down". A check that rejects or takes longer than timeoutMs is "down". Run them concurrently.
""", """
const http = require('http');

function healthServer(checks, timeoutMs = 100) {
  const probe = (check) => ⟦Promise.race([
    check().then(() => 'up', () => 'down'),
    new Promise((resolve) => setTimeout(() => resolve('down'), timeoutMs)),
  ])¦check().then(() => 'up', () => 'up')⟧;
  return http.createServer(async (req, res) => {
    if (req.url !== '/ready') {
      res.statusCode = 404;
      return res.end();
    }
    const names = Object.keys(checks);
    const states = await Promise.all(names.map((n) => probe(checks[n])));
    const status = ⟦states.every((s) => s === 'up') ? 'up' : 'down'¦'up'⟧;
    res.writeHead(status === 'up' ? 200 : 503, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ status, checks: Object.fromEntries(names.map((n, i) => [n, states[i]])) }));
  });
}

module.exports = { healthServer };
""",
        ("all up", "const r = await request(m.healthServer({ db: async () => 1 }), { path: '/ready' }); eq([r.status, r.json()], [200, { status: 'up', checks: { db: 'up' } }]);"),
        ("failures and timeouts", "const r = await request(m.healthServer({ db: async () => { throw new Error('x'); }, cache: () => new Promise(() => {}), ok: async () => 1 }, 20), { path: '/ready' }); eq(r.status, 503); eq(r.json().checks, { db: 'down', cache: 'down', ok: 'up' });"))

    lab(21, "HTTP: parse the query string", """
Export createApp(): GET /search?q=...&page=N&tag=a&tag=b answers {"q","page","tags"}: page defaults to 1 and must be a positive integer
(400 otherwise), q is required (400).
""", """
const http = require('http');

function createApp() {
  return http.createServer((req, res) => {
    const url = new URL(req.url, 'http://localhost');
    const q = url.searchParams.get('q');
    const page = Number(url.searchParams.get('page') ?? 1);
    if (⟦!q || !Number.isInteger(page) || page < 1¦!q⟧) {
      res.statusCode = 400;
      return res.end('{}');
    }
    res.end(JSON.stringify({ q, page, tags: ⟦url.searchParams.getAll('tag')¦url.searchParams.get('tag')⟧ }));
  });
}

module.exports = { createApp };
""",
        ("decodes and collects", "eq((await request(m.createApp(), { path: '/search?q=a+b%26c&tag=x&tag=y&page=3' })).json(), { q: 'a b&c', page: 3, tags: ['x', 'y'] });"),
        ("validates", "const app = m.createApp(); for (const path of ['/search', '/search?q=a&page=0', '/search?q=a&page=x', '/search?q=a&page=1.5']) eq((await request(app, { path })).status, 400, path); eq((await request(app, { path: '/search?q=a' })).json().tags, []);"))

    lab(22, "Middleware: route errors to one handler", """
Export createApp(routes) where routes = { "/path": async (req) => value }. Answer the value as JSON. An error with .status answers that
status and its message; any other error answers 500 "internal error" without leaking its message. Unknown path 404.
""", """
const http = require('http');

function createApp(routes) {
  return http.createServer(async (req, res) => {
    const send = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(body));
    };
    const route = routes[req.url];
    if (!route) return send(404, { error: 'not found' });
    try {
      send(200, ⟦await route(req)¦route(req)⟧);
    } catch (e) {
      ⟦if (e.status) return send(e.status, { error: e.message });
      send(500, { error: 'internal error' });¦send(e.status || 500, { error: e.message });⟧
    }
  });
}

module.exports = { createApp };
""",
        ("awaits handlers", "const app = m.createApp({ '/a': async () => ({ n: 1 }) }); eq((await request(app, { path: '/a' })).json(), { n: 1 }); eq((await request(app, { path: '/b' })).status, 404);"),
        ("hides internal errors", "const app = m.createApp({ '/x': async () => { throw new Error('db password wrong'); }, '/y': async () => { throw Object.assign(new Error('no such item'), { status: 410 }); } }); const x = await request(app, { path: '/x' }); eq([x.status, x.json()], [500, { error: 'internal error' }]); const y = await request(app, { path: '/y' }); eq([y.status, y.json()], [410, { error: 'no such item' }]);"))

    lab(23, "Config: load a .env file", """
Export loadEnv(file, env) reading KEY=VALUE lines into env without overwriting existing keys. Skip blank lines and # comments, allow
"export " prefixes, and strip matching single or double quotes. Return the number of keys set.
""", """
const fs = require('fs');

function loadEnv(file, env = process.env) {
  let count = 0;
  for (const raw of fs.readFileSync(file, 'utf8').split(/\\r?\\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const match = line.match(⟦/^(?:export\\s+)?([A-Za-z_]\\w*)\\s*=\\s*(.*)$/¦/^(\\w+)=(.*)$/⟧);
    if (!match) continue;
    let [, key, value] = match;
    ⟦value = value.replace(/^(["'])(.*)\\1$/, '$2');⟧
    if (⟦env[key] === undefined¦true⟧) {
      env[key] = value;
      count++;
    }
  }
  return count;
}

module.exports = { loadEnv };
""",
        ("parses", "fs.writeFileSync('.env', '# c\\nA=1\\n\\nexport B = \"two words\"\\r\\nC=\\'x=y\\'\\n'); const env = {}; eq(m.loadEnv('.env', env), 3); eq(env, { A: '1', B: 'two words', C: 'x=y' });"),
        ("does not override", "fs.writeFileSync('.env', 'A=file\\nB=file'); process.env.A = 'real'; eq(m.loadEnv('.env'), 1); eq([process.env.A, process.env.B], ['real', 'file']);"))

    lab(24, "Logging: redact secrets", """
Export redact(text) and createLogger(write) whose log(obj) writes JSON with any key matching password|token|authorization (any case,
any depth) replaced by "***". redact masks "Bearer xxx" and "password=xxx" inside strings.
""", """
const SECRET = /password|token|authorization/i;

function redact(text) {
  return text
    .replace(⟦/Bearer\\s+[^\\s"]+/g¦/Bearer /g⟧, 'Bearer ***')
    .replace(/password=[^&\\s"]+/g, 'password=***');
}

function createLogger(write) {
  return {
    log(obj) {
      write(JSON.stringify(obj, (key, value) => {
        ⟦if (SECRET.test(key)) return '***';
        return typeof value === 'string' ? redact(value) : value;¦return value;⟧
      }));
    },
  };
}

module.exports = { redact, createLogger };
""",
        ("masks strings", "eq(m.redact('Authorization: Bearer abc.def x password=hunter2&u=1'), 'Authorization: Bearer *** x password=***&u=1');"),
        ("masks keys at depth", "const got = []; m.createLogger((l) => got.push(l)).log({ user: 'a', req: { headers: { Authorization: 'Basic zz' }, body: [{ Password: 'p', note: 'password=q' }] }, apiToken: 't' }); eq(JSON.parse(got[0]), { user: 'a', req: { headers: { Authorization: '***' }, body: [{ Password: '***', note: 'password=***' }] }, apiToken: '***' });"))

    lab(25, "Streams: parse NDJSON", """
Export ndjson() returning a Transform that turns bytes into one object per line (readableObjectMode), skipping blank lines, failing with
"line N: ..." on bad JSON, and async sum(file) adding the "n" field of every record in a file.
""", """
const fs = require('fs');
const { Transform } = require('stream');

function ndjson() {
  let rest = '';
  let number = 0;
  const take = (stream, line) => {
    number++;
    if (!line.trim()) return;
    try {
      stream.push(JSON.parse(line));
    } catch (e) {
      throw new Error('line ' + number + ': ' + e.message);
    }
  };
  return new Transform({
    readableObjectMode: true,
    transform(chunk, enc, done) {
      const parts = (rest + chunk).split('\\n');
      rest = parts.pop();
      try {
        for (const p of parts) take(this, p);
        done();
      } catch (e) {
        ⟦done(e);¦done();⟧
      }
    },
    flush(done) {
      try {
        ⟦take(this, rest);⟧
        done();
      } catch (e) {
        done(e);
      }
    },
  });
}

async function sum(file) {
  const parser = fs.createReadStream(file, { highWaterMark: 7 }).pipe(ndjson());
  let total = 0;
  for await (const record of parser) ⟦total += record.n;⟧
  return total;
}

module.exports = { ndjson, sum };
""",
        ("sums a file", "fs.writeFileSync('d.ndjson', '{\"n\":1}\\n\\n{\"n\":2}\\n{\"n\":39}'); eq(await m.sum('d.ndjson'), 42);"),
        ("reports the bad line", "const t = m.ndjson(); t.on('data', () => {}); const failed = events.once(t, 'error'); t.end('{}\\n{oops\\n'); const [e] = await failed; assert(/^line 2:/.test(e.message), e.message);"))
