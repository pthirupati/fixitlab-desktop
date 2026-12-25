/* Runs inside the WebAssembly QuickJS (started with --std): enough of Node for labs and the playground. */
(function (g) {
  'use strict';
  const std = g.std, os = g.os;
  delete g.std; delete g.os; delete g.bjson;
  os.chdir('/work');
  std.loadScript('/boot/web.js');

  const out = { write: (s) => { std.out.puts(String(s)); std.out.flush(); return true; }, on: () => out, isTTY: false };
  const err = { write: (s) => { std.err.puts(String(s)); std.err.flush(); return true; }, on: () => err, isTTY: false };

  /* console.log formatting, close to Node's util.inspect for ordinary values */
  const quote = (s) => {
    const q = !s.includes("'") ? "'" : !s.includes('"') ? '"' : '`';
    return q + s.replace(/\\/g, '\\\\').replace(/\n/g, '\\n').replace(/\t/g, '\\t').split(q).join('\\' + q) + q;
  };
  const key = (k) => (typeof k === 'symbol' ? '[' + String(k) + ']' : /^[A-Za-z_$][\w$]*$/.test(k) ? k : quote(k));
  const wrap = (open, parts, close, indent) => {
    if (!parts.length) return open + close;
    const one = open + ' ' + parts.join(', ') + ' ' + close;
    if (one.length + indent <= 72 && !one.includes('\n')) return one;
    const pad = ' '.repeat(indent + 2);
    return open + '\n' + pad + parts.join(',\n' + pad) + '\n' + ' '.repeat(indent) + close;
  };
  function inspect(v, depth, seen, indent) {
    if (typeof v === 'string') return quote(v);
    if (typeof v === 'bigint') return v + 'n';
    if (typeof v === 'symbol') return String(v);
    if (typeof v === 'function') {
      const kind = /^class\b/.test(Function.prototype.toString.call(v)) ? 'class' : 'Function';
      return kind === 'class' ? '[class ' + (v.name || '(anonymous)') + ']' : '[Function: ' + (v.name || '(anonymous)') + ']';
    }
    if (v === null || typeof v !== 'object') return Object.is(v, -0) ? '-0' : String(v);
    if (v instanceof Error) return v.name + ': ' + v.message + '\n' + (v.stack || '').replace(/\n$/, '');
    if (v instanceof Date) return isNaN(v) ? 'Invalid Date' : v.toISOString();
    if (v instanceof RegExp) return String(v);
    if (v instanceof Promise) return 'Promise { <pending> }';
    if (seen.includes(v)) return '[Circular *1]';
    const inner = (x) => inspect(x, depth + 1, [...seen, v], indent + 2);
    if (Array.isArray(v)) {
      if (depth > 2) return '[Array]';
      const parts = v.slice(0, 100).map(inner);
      if (v.length > 100) parts.push('... ' + (v.length - 100) + ' more items');
      return wrap('[', parts, ']', indent);
    }
    if (v instanceof Map) return wrap('Map(' + v.size + ') {', [...v].map(([k, x]) => inner(k) + ' => ' + inner(x)), '}', indent);
    if (v instanceof Set) return wrap('Set(' + v.size + ') {', [...v].map(inner), '}', indent);
    const proto = Object.getPrototypeOf(v);
    const name = proto === null ? '[Object: null prototype] ' : proto.constructor && proto.constructor !== Object ? proto.constructor.name + ' ' : '';
    if (depth > 2) return '[' + (name.trim() || 'Object') + ']';
    const keys = [...Object.keys(v), ...Object.getOwnPropertySymbols(v).filter((s) => Object.prototype.propertyIsEnumerable.call(v, s))];
    return name + wrap('{', keys.map((k) => key(k) + ': ' + inner(v[k])), '}', indent);
  }
  function format(args) {
    let i = 0, text = '';
    if (typeof args[0] === 'string') {
      i = 1;
      text = args[0].replace(/%([sdifjoOc%])/g, (m, c) => {
        if (c === '%') return '%';
        if (i >= args.length) return m;
        const a = args[i++];
        if (c === 's') return typeof a === 'string' ? a : inspect(a, 0, [], 0);
        if (c === 'd' || c === 'i') return String(c === 'i' ? parseInt(a, 10) : Number(a));
        if (c === 'f') return String(parseFloat(a));
        if (c === 'j') return JSON.stringify(a);
        if (c === 'c') return '';
        return inspect(a, 0, [], 0);
      });
    }
    const rest = args.slice(i).map((a) => (typeof a === 'string' ? a : inspect(a, 0, [], 0)));
    return (i ? [text, ...rest] : rest).join(' ');
  }
  let groups = '';
  const counts = {}, timers = {};
  const line = (stream) => (...a) => stream.write(groups + format(a).split('\n').join('\n' + groups) + '\n');
  const log = line(out), warn = line(err);
  g.console = {
    log, info: log, debug: log, trace: warn, warn, error: warn, dir: (v) => log(inspect(v, 0, [], 0)),
    assert: (c, ...a) => { if (!c) warn('Assertion failed' + (a.length ? ': ' + format(a) : '')); },
    group: (...a) => { if (a.length) log(...a); groups += '  '; }, groupEnd: () => { groups = groups.slice(2); },
    count: (k = 'default') => log(k + ': ' + (counts[k] = (counts[k] || 0) + 1)), countReset: (k = 'default') => { counts[k] = 0; },
    time: (k = 'default') => { timers[k] = Date.now(); }, timeEnd: (k = 'default') => log(k + ': ' + (Date.now() - timers[k]) + 'ms'),
    table: (v) => log(inspect(v, 0, [], 0)),
  };

  /* timers on QuickJS's own event loop */
  g.setTimeout = (fn, ms, ...a) => os.setTimeout(() => fn(...a), ms || 0);
  g.clearTimeout = (id) => { if (id !== undefined && id !== null) os.clearTimeout(id); };
  g.setImmediate = (fn, ...a) => g.setTimeout(fn, 0, ...a);
  g.clearImmediate = g.clearTimeout;
  const intervals = new Map();
  let nextInterval = 1;
  g.setInterval = (fn, ms, ...a) => {
    const id = nextInterval++;
    const tick = () => { intervals.set(id, os.setTimeout(() => { if (!intervals.has(id)) return; tick(); fn(...a); }, ms || 1)); };
    tick();
    return id;
  };
  g.clearInterval = (id) => { if (intervals.has(id)) { os.clearTimeout(intervals.get(id)); intervals.delete(id); } };
  if (!g.queueMicrotask) g.queueMicrotask = (fn) => { Promise.resolve().then(fn); };
  if (!g.structuredClone) {
    g.structuredClone = function clone(v, seen = new Map()) {
      if (v === null || typeof v !== 'object') { if (typeof v === 'function' || typeof v === 'symbol') throw new TypeError('value could not be cloned'); return v; }
      if (seen.has(v)) return seen.get(v);
      let c;
      if (v instanceof Date) c = new Date(v.getTime());
      else if (v instanceof RegExp) c = new RegExp(v.source, v.flags);
      else if (v instanceof Map) { c = new Map(); seen.set(v, c); v.forEach((x, k) => c.set(clone(k, seen), clone(x, seen))); return c; }
      else if (v instanceof Set) { c = new Set(); seen.set(v, c); v.forEach((x) => c.add(clone(x, seen))); return c; }
      else c = Array.isArray(v) ? [] : {};
      seen.set(v, c);
      for (const k of Object.keys(v)) c[k] = clone(v[k], seen);
      return c;
    };
  }

  /* en-US number formatting: QuickJS has no Intl */
  const plain = (n, opts) => {
    const o = opts || {};
    if (!isFinite(n)) return isNaN(n) ? 'NaN' : (n < 0 ? '-∞' : '∞');
    const money = o.style === 'currency', percent = o.style === 'percent';
    const min = o.minimumFractionDigits ?? (money ? 2 : 0);
    const max = Math.max(min, o.maximumFractionDigits ?? (money ? 2 : percent ? 0 : 3));
    let [int, frac = ''] = Math.abs(percent ? n * 100 : n).toFixed(max).split('.');
    while (frac.length > min && frac.endsWith('0')) frac = frac.slice(0, -1);
    if (o.useGrouping !== false) int = int.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (n < 0 ? '-' : '') + (money ? '$' : '') + int + (frac ? '.' + frac : '') + (percent ? '%' : '');
  };
  Number.prototype.toLocaleString = function (locale, opts) { return plain(Number(this), opts); };

  const env = { HOME: '/tmp', PATH: '', LANG: 'C.UTF-8', NODE_ENV: undefined };
  delete env.NODE_ENV;
  let exitCode = 0;
  g.process = {
    argv: ['node', ...g.scriptArgs.slice(1)], env, stdout: out, stderr: err, platform: 'linux', arch: 'x64', pid: 1,
    versions: { node: '22.0.0' }, version: 'v22.0.0', cwd: () => '/work', uptime: () => 0,
    exit: (code) => { std.out.flush(); std.err.flush(); std.exit(code ?? exitCode); },
    get exitCode() { return exitCode; }, set exitCode(v) { exitCode = v; },
    on: () => g.process, once: () => g.process, nextTick: (fn, ...a) => { Promise.resolve().then(() => fn(...a)); },
    hrtime: Object.assign(() => { const t = Date.now(); return [Math.floor(t / 1000), (t % 1000) * 1e6]; }, { bigint: () => BigInt(Date.now()) * 1000000n }),
    memoryUsage: () => ({ rss: 0, heapTotal: 0, heapUsed: 0, external: 0 }),
  };
  g.global = g;

  const util = { format: (...a) => format(a), inspect: (v) => inspect(v, 0, [], 0) };
  const path = {
    sep: '/',
    basename: (p, e) => { const b = String(p).replace(/\/+$/, '').split('/').pop(); return e && b.endsWith(e) ? b.slice(0, -e.length) : b; },
    dirname: (p) => { const s = String(p).replace(/\/+$/, ''); const i = s.lastIndexOf('/'); return i < 0 ? '.' : i === 0 ? '/' : s.slice(0, i); },
    extname: (p) => { const b = String(p).split('/').pop(); const i = b.lastIndexOf('.'); return i > 0 ? b.slice(i) : ''; },
    join: (...p) => path.normalize(p.filter(Boolean).join('/')),
    normalize: (p) => {
      const abs = p.startsWith('/'), stack = [];
      for (const part of p.split('/')) {
        if (!part || part === '.') continue;
        if (part === '..' && stack.length && stack[stack.length - 1] !== '..') stack.pop();
        else if (part !== '..' || !abs) stack.push(part);
      }
      return (abs ? '/' : '') + stack.join('/') || '.';
    },
    resolve: (...p) => path.normalize(p.reduce((a, b) => (String(b).startsWith('/') ? b : a + '/' + b), '/work')),
  };
  const deep = (a, b, strict) => {
    if (Object.is(a, b) || (!strict && a == b)) return true;
    if (typeof a !== 'object' || typeof b !== 'object' || !a || !b) return false;
    if (strict && Object.getPrototypeOf(a) !== Object.getPrototypeOf(b)) return false;
    if (a instanceof Map || a instanceof Set) return a.size === b.size && deep([...a], [...b], strict);
    if (a instanceof Date) return a.getTime() === b.getTime();
    const ka = Object.keys(a);
    return ka.length === Object.keys(b).length && ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && deep(a[k], b[k], strict));
  };
  const fail = (m, d) => { throw Object.assign(new Error(m || d), { name: 'AssertionError', code: 'ERR_ASSERTION' }); };
  const assert = (c, m) => { if (!c) fail(m, 'assertion failed'); };
  Object.assign(assert, {
    ok: assert, fail: (m) => fail(m, 'Failed'),
    equal: (a, b, m) => { if (a != b) fail(m, a + ' == ' + b); },
    strictEqual: (a, b, m) => { if (!Object.is(a, b)) fail(m, a + ' === ' + b); },
    notStrictEqual: (a, b, m) => { if (Object.is(a, b)) fail(m, a + ' !== ' + b); },
    deepEqual: (a, b, m) => { if (!deep(a, b, false)) fail(m, 'values are not deeply equal'); },
    deepStrictEqual: (a, b, m) => { if (!deep(a, b, true)) fail(m, 'values are not deeply strict equal'); },
    throws: (f, m) => { try { f(); } catch (e) { return; } fail(typeof m === 'string' ? m : '', 'Missing expected exception'); },
  });
  const modules = { util, path, assert, buffer: { Buffer: g.Buffer }, url: { URL: g.URL, URLSearchParams: g.URLSearchParams } };
  g.require = (name) => {
    const m = modules[String(name).replace(/^node:/, '')];
    if (m) return m;
    throw Object.assign(new Error("Cannot find module '" + name + "' (not available in FixItLab's sandbox)"), { code: 'MODULE_NOT_FOUND' });
  };

  const report = (e) => {
    std.err.puts(e instanceof Error ? e.name + ': ' + e.message + '\n' + (e.stack || '').split('\n').filter((l) => !l.includes('/boot/') && !l.includes('at call (native)')).join('\n') : 'Uncaught ' + inspect(e, 0, [], 0) + '\n');
    std.err.flush();
  };
  const read = (file) => {
    const text = std.loadFile(file);
    if (text === null) throw new Error("Cannot find module '" + file + "'");
    return text;
  };

  const [mode, target] = g.scriptArgs.slice(1);
  let source;
  if (mode === '-e') source = target;
  else if (mode === 'sealed') {
    // The same seal as the native route: the harness and its tests are removed before any learner code runs.
    try { source = read('_payload.dat'); } finally { for (const f of ['_payload.dat', target]) os.remove(f); }
    if (os.stat('_payload.dat')[1] === 0) { std.err.puts('sandbox could not seal the harness\n'); std.exit(3); }
  } else source = read(target);
  g.process.argv = ['node', '/work/' + (mode === '-e' ? '' : target)];
  try {
    const module = { exports: {} };
    new Function('require', 'module', 'exports', '__filename', '__dirname', source.replace(/^#!.*/, ''))
      .call(module.exports, g.require, module, module.exports, '/work/' + target, '/work');
  } catch (e) {
    report(e);
    std.exit(1);
  }
})(globalThis);
