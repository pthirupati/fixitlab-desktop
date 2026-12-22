"""Reference (known-correct) solutions for the coding labs that have no entry in the scenario banks.

These are NEVER written into scenario.yaml (the learner must not see them).  They exist so that
``scripts/coding_lab_audit.py`` and ``backend/tests/test_coding_lab_integrity.py`` can prove every
active coding lab passes when solved (fail-before / pass-after), for the academy template families
(one reference per function; the numbered variants only change constants) and the hand-written
nodejs / react / python / javascript labs that live outside coding_gen's banks.
"""
from __future__ import annotations

import re

# ── python academy (entry: solution.py) ─────────────────────────────────────
PY = {
    "venv_python_bin": "def venv_python_bin(root):\n    return root.rstrip('/') + '/bin/python'\n",
    "join_path": "def join_path(base, name):\n    return base.rstrip('/') + '/' + name.lstrip('/')\n",
    "json_status": "def json_status(code):\n    return {'status': code, 'ok': 200 <= code < 300}\n",
    "assert_equal": "def assert_equal(a, b):\n    if a != b:\n        raise AssertionError(f'{a!r} != {b!r}')\n    return True\n",
    "format_log": "def format_log(level, msg):\n    return f'[{level.upper()}] {msg}'\n",
    "safe_int": "def safe_int(s, default=0):\n    try:\n        return int(s)\n    except (ValueError, TypeError):\n        return default\n",
    "parse_flag": "def parse_flag(argv, name):\n    return ('--' + name) in argv\n",
    "normalize_version": "def normalize_version(v):\n    return v[1:] if v[:1] in ('v', 'V') else v\n",
    "gather_results": "def gather_results(items):\n    return [i for i in items]\n",
    "chunk_list": "def chunk_list(items, size):\n    return [items[i:i + size] for i in range(0, len(items), size)]\n",
    # hand-written
    "fizzbuzz": (
        "def fizzbuzz(n):\n    result = []\n    for i in range(1, n + 1):\n"
        "        if i % 15 == 0:\n            result.append('FizzBuzz')\n"
        "        elif i % 3 == 0:\n            result.append('Fizz')\n"
        "        elif i % 5 == 0:\n            result.append('Buzz')\n"
        "        else:\n            result.append(str(i))\n    return result\n"
    ),
    "two_sum": (
        "def two_sum(nums, target):\n    seen = {}\n    for j, x in enumerate(nums):\n"
        "        if target - x in seen:\n            return [seen[target - x], j]\n"
        "        seen[x] = j\n"
    ),
}

# ── javascript-runtime academy + hand labs (entry: solution.js) ─────────────
JS = {
    # javascript
    "arraySum": "function arraySum(arr) {\n  return arr.reduce((a, b) => a + Number(b), 0);\n}\n",
    "pick": "function pick(obj, keys) {\n  const out = {};\n  for (const k of keys) { if (k in obj) out[k] = obj[k]; }\n  return out;\n}\n",
    "thenMap": "function thenMap(value, fn) {\n  return fn(value);\n}\n",
    "compose": "function compose(f, g) {\n  return (x) => f(g(x));\n}\n",
    "buildButtonLabel": "function buildButtonLabel(count) {\n  return `Click (${count})`;\n}\n",
    "parseJsonSafe": "function parseJsonSafe(text) {\n  try { return JSON.parse(text); } catch (e) { return null; }\n}\n",
    "assertEqual": "function assertEqual(a, b) {\n  if (a !== b) throw new Error(`expected ${String(a)} === ${String(b)}`);\n  return true;\n}\n",
    "entryPath": "function entryPath(dir, file) {\n  if (!dir) return file;\n  return dir.replace(/\\/+$/, '') + '/' + file;\n}\n",
    "validateEmail": "function validateEmail(s) {\n  const at = s.indexOf('@');\n  return at > 0 && s.indexOf('.', at) > at + 1 && s.indexOf('.', at) < s.length - 0;\n}\n",
    "unique": "function unique(arr) {\n  return arr.filter((v, i) => arr.indexOf(v) === i);\n}\n",
    "flatten": "function flatten(arr) {\n  const out = [];\n  for (const x of arr) { if (Array.isArray(x)) out.push(...flatten(x)); else out.push(x); }\n  return out;\n}\n",
    # nodejs
    "routePath": "function routePath(base, resource) {\n  return base.replace(/\\/+$/, '') + '/' + resource.replace(/^\\/+/, '');\n}\n",
    "composeMiddleware": "function composeMiddleware(a, b) {\n  return (x) => b(a(x));\n}\n",
    "envInt": "function envInt(raw, fallback) {\n  const n = parseInt(raw, 10);\n  return Number.isNaN(n) ? fallback : n;\n}\n",
    "jsonLog": "function jsonLog(level, msg) {\n  return JSON.stringify({ level, msg });\n}\n",
    "chunkJoin": "function chunkJoin(chunks) {\n  return chunks.join('');\n}\n",
    "shardIndex": "function shardIndex(id, shards) {\n  return ((id % shards) + shards) % shards;\n}\n",
    "sanitizeHeader": "function sanitizeHeader(v) {\n  return String(v).replace(/[\\r\\n]/g, '');\n}\n",
    "expectEq": "function expectEq(a, b) {\n  if (a !== b) throw new Error('not equal');\n  return true;\n}\n",
    "sqlIdent": "function sqlIdent(name) {\n  return '\"' + String(name).replace(/\"/g, '\"\"') + '\"';\n}\n",
    "healthOk": "function healthOk(statusCode) {\n  return statusCode >= 200 && statusCode < 300;\n}\n",
    # react
    "createGreeting": "function createGreeting(name) {\n  return { type: 'h1', props: { children: 'Hello, ' + name } };\n}\n",
    "createCounter": "function createCounter(initial = 0) {\n  let v = initial;\n  return { get value() { return v; }, inc() { v += 1; }, dec() { v -= 1; } };\n}\n",
    "once": "function once(fn) {\n  let called = false, result;\n  return function (...args) {\n    if (!called) { called = true; result = fn.apply(this, args); }\n    return result;\n  };\n}\n",
    "matchPath": "function matchPath(pattern, path) {\n  return pattern === '*' || pattern === path;\n}\n",
    "required": "function required(value) {\n  return typeof value === 'string' && value.trim().length > 0;\n}\n",
    "ariaLabel": "function ariaLabel(action, name) {\n  return `${action} ${name}`;\n}\n",
    "memoize": "function memoize(fn) {\n  let has = false, lastArg, lastRes;\n  return (x) => {\n    if (has && lastArg === x) return lastRes;\n    lastArg = x; lastRes = fn(x); has = true;\n    return lastRes;\n  };\n}\n",
    "safeRender": "function safeRender(fn) {\n  try { return fn(); } catch (e) { return { error: true, message: e.message }; }\n}\n",
    "createStore": "function createStore(initial) {\n  let state = initial;\n  return { getState: () => state, setState: (v) => { state = v; } };\n}\n",
    "shallowEqual": (
        "function shallowEqual(a, b) {\n  const ka = Object.keys(a), kb = Object.keys(b);\n"
        "  if (ka.length !== kb.length) return false;\n"
        "  return ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && a[k] === b[k]);\n}\n"
    ),
    # java-titled labs (graded as JavaScript)
    "parseMavenCoord": (
        "function parseMavenCoord(s) {\n  const p = s.split(':');\n  if (p.length !== 3) return null;\n"
        "  return { group: p[0], artifact: p[1], version: p[2] };\n}\n"
    ),
    "gradleTaskName": "function gradleTaskName(project, task) {\n  return ':' + project.replace(/^:+/, '') + ':' + task;\n}\n",
    "healthStatus": "function healthStatus(up) {\n  return up ? 'UP' : 'DOWN';\n}\n",
    "assertSame": "function assertSame(a, b) {\n  if (!Object.is(a, b)) throw new Error('not same');\n  return true;\n}\n",
    "formatLog": "function formatLog(level, msg) {\n  return `[${level.toUpperCase()}] ${msg}`;\n}\n",
    "jdbcUrl": "function jdbcUrl(host, db) {\n  return `jdbc:postgresql://${host}/${db}`;\n}\n",
    "heapMb": "function heapMb(bytes) {\n  return Math.floor(bytes / 1048576);\n}\n",
    "maskSecret": "function maskSecret(s) {\n  if (s.length < 4) return '***';\n  return s.slice(0, 2) + '***' + s.slice(-1);\n}\n",
    "statusClass": (
        "function statusClass(code) {\n  if (code >= 200 && code < 300) return '2xx';\n"
        "  if (code >= 300 && code < 400) return '3xx';\n  if (code >= 400 && code < 500) return '4xx';\n"
        "  if (code >= 500 && code < 600) return '5xx';\n  return 'other';\n}\n"
    ),
    "jarName": "function jarName(artifact, version) {\n  return `${artifact}-${version}.jar`;\n}\n",
    # hand-written nodejs
    "safeCall": (
        "function safeCall(fn) {\n  try {\n    const value = fn();\n    return { ok: true, value };\n"
        "  } catch (e) {\n    return { ok: false, error: e.message };\n  }\n}\n"
    ),
    "makeResolved": "function makeResolved(value) {\n  return new Promise((resolve, reject) => {\n    resolve(value);\n  });\n}\n",
    "loadConfig": r"""function isPlain(v) { return v !== null && typeof v === 'object' && !Array.isArray(v); }
function deepMerge(a, b) {
  const out = {};
  for (const k of Object.keys(a)) out[k] = isPlain(a[k]) ? deepMerge(a[k], {}) : (Array.isArray(a[k]) ? a[k].slice() : a[k]);
  for (const k of Object.keys(b)) {
    if (isPlain(b[k]) && isPlain(out[k])) out[k] = deepMerge(out[k], b[k]);
    else if (isPlain(b[k])) out[k] = deepMerge(b[k], {});
    else out[k] = Array.isArray(b[k]) ? b[k].slice() : b[k];
  }
  return out;
}
function typeOf(v) { return Array.isArray(v) ? 'array' : (v === null ? 'null' : typeof v); }
function loadConfig(layers, schema) {
  let merged = {};
  for (const l of layers) merged = deepMerge(merged, l);
  const errors = [];
  for (const key of Object.keys(schema).sort()) {
    const rule = schema[key];
    if (!(key in merged)) {
      if ('default' in rule) { merged[key] = isPlain(rule.default) ? deepMerge(rule.default, {}) : rule.default; }
      else if (rule.required) { errors.push('missing required key: ' + key); }
      continue;
    }
    if (rule.type && typeOf(merged[key]) !== rule.type) errors.push('invalid type for ' + key + ': expected ' + rule.type);
  }
  return errors.length ? { ok: false, errors } : { ok: true, config: merged };
}
""",
    "debounce": (
        "function debounce(fn, waitMs, clock) {\n  let id = null;\n  return function (...args) {\n"
        "    if (id !== null) clock.clearTimeout(id);\n    id = clock.setTimeout(() => { id = null; fn(...args); }, waitMs);\n  };\n}\n"
    ),
    "retryWithBackoff": (
        "function retryWithBackoff(fn, options) {\n  const { retries, baseMs, sleep } = options;\n  let lastErr;\n"
        "  for (let i = 0; i <= retries; i++) {\n    try { return fn(); } catch (e) {\n      lastErr = e;\n"
        "      if (i < retries) sleep(baseMs * 2 ** i);\n    }\n  }\n  throw lastErr;\n}\n"
    ),
    # hand-written react
    "cartReducer": r"""function cartReducer(state, action) {
  switch (action.type) {
    case 'ADD_ITEM': {
      const exists = state.items.some((it) => it.id === action.item.id);
      if (exists) {
        return { ...state, items: state.items.map((it) => it.id === action.item.id ? { ...it, qty: it.qty + 1 } : it) };
      }
      return { ...state, items: [...state.items, { id: action.item.id, name: action.item.name, qty: 1 }] };
    }
    case 'REMOVE_ITEM':
      return { ...state, items: state.items.filter((it) => it.id !== action.id) };
    default:
      return state;
  }
}
""",
    "applyUpdates": (
        "function applyUpdates(state, updates) {\n  let result = state;\n  for (const update of updates) {\n"
        "    result = typeof update === 'function' ? update(result) : update;\n  }\n  return result;\n}\n"
    ),
    "normalizeAuthors": r"""function normalizeAuthors(authorList) {
  const authors = { entities: {}, ids: [] };
  const posts = { entities: {}, ids: [] };
  for (const a of authorList) {
    authors.ids.push(a.id);
    authors.entities[a.id] = { id: a.id, name: a.name, postIds: a.posts.map((p) => p.id) };
    for (const p of a.posts) {
      posts.ids.push(p.id);
      posts.entities[p.id] = { id: p.id, authorId: a.id, title: p.title };
    }
  }
  return { authors, posts };
}
function denormalizeAuthor(store, authorId) {
  const a = store.authors.entities[authorId];
  if (!a) return null;
  return { id: a.id, name: a.name, posts: a.postIds.map((pid) => ({ id: pid, title: store.posts.entities[pid].title })) };
}
function upsertPost(store, post) {
  const exists = Object.prototype.hasOwnProperty.call(store.posts.entities, post.id);
  const posts = {
    entities: { ...store.posts.entities, [post.id]: { ...(exists ? store.posts.entities[post.id] : {}), ...post } },
    ids: exists ? store.posts.ids.slice() : [...store.posts.ids, post.id],
  };
  let authors = store.authors;
  const au = store.authors.entities[post.authorId];
  if (!exists && au) {
    authors = { ...store.authors, entities: { ...store.authors.entities, [au.id]: { ...au, postIds: [...au.postIds, post.id] } } };
  }
  return { ...store, authors, posts };
}
""",
    "selectVisibleTodos": r"""function selectVisibleTodos(todos, options) {
  const { filter = 'all', query = '', sort = 'created' } = options || {};
  const q = query.toLowerCase();
  let out = todos.filter((t) => filter === 'active' ? t.done === false : filter === 'completed' ? t.done === true : true)
    .filter((t) => q === '' || t.title.toLowerCase().includes(q));
  out = out.slice();
  if (sort === 'alpha') out.sort((a, b) => a.title.localeCompare(b.title));
  else out.sort((a, b) => a.createdAt - b.createdAt);
  return out;
}
""",
    "validateSignup": r"""function validateSignup(values) {
  const errors = {};
  const email = String(values.email == null ? '' : values.email).trim();
  if (!email) errors.email = 'Email is required';
  else {
    const parts = email.split('@');
    if (parts.length !== 2 || !parts[0] || !parts[1]) errors.email = 'Email is invalid';
  }
  const pw = values.password == null ? '' : String(values.password);
  if (!pw) errors.password = 'Password is required';
  else if (pw.length < 8) errors.password = 'Password must be at least 8 characters';
  else if (!/\d/.test(pw)) errors.password = 'Password must contain a number';
  if (values.confirm !== values.password) errors.confirm = 'Passwords do not match';
  const age = typeof values.age === 'number' ? values.age : Number(values.age);
  if (!(age >= 18)) errors.age = 'You must be at least 18';
  return { errors, isValid: Object.keys(errors).length === 0 };
}
""",
}

_FN = re.compile(r"^\s*(?:async\s+)?(?:def|function)\s+(\w+)", re.M)

# HTML labs: topic -> {path: content}.  Filled by html_references.py (imported lazily below).


def entry_fn(src: str):
    m = _FN.search(src or "")
    return m.group(1) if m else None


def reference_files(slug: str, tech: str, spec: dict, base: dict):
    """Return the full {path: content} map for a correct solution, or None if unknown."""
    entry = spec.get("entrypoint") or ""
    if tech == "html" or spec.get("language") == "html":
        try:
            import html_references as hr
        except Exception:
            return None
        fixed = hr.reference_for(slug, spec, base)
        if fixed is None:
            return None
        out = dict(base)
        out.update(fixed)
        return out
    fn = entry_fn(base.get(entry, ""))
    table = PY if spec.get("language") == "python" else JS
    if fn and fn in table:
        out = dict(base)
        out[entry] = table[fn]
        return out
    return None
