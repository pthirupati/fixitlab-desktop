/**
 * Client-side Python execution via Pyodide (free, MIT, WASM).
 *
 * Pyodide runs in a Web Worker inside a sandboxed, opaque-origin frame (see
 * isolatedRunner.js), so learner code cannot reach the page or the local API and
 * an endless loop can be stopped. The runtime is loaded on first use and kept
 * until a run times out. If it can't be loaded, calls resolve with
 * `runtimeMissing` so the IDE can degrade gracefully instead of crashing.
 *
 * IMPORTANT: this runner is for the user-facing Run button and VISIBLE tests
 * only. It is convenience, not a source of truth — the authoritative pass/fail
 * decision (including hidden tests) is always made on the backend.
 */

// Pin the version so a runtime bump can never silently change behaviour. This
// string is asserted against the installed package by
// frontend/scripts/vendor-assets.mjs, which fails the build on a mismatch.
const PYODIDE_VERSION = 'v0.26.2'

// Pyodide is served SAME-ORIGIN. There is deliberately no CDN fallback:
//   1. it never worked in production anyway — gateway/nginx.prod.conf ships
//      `script-src 'self' 'unsafe-inline' 'unsafe-eval' https://checkout.razorpay.com`,
//      so a cdn.jsdelivr.net <script> was refused by CSP before it ever hit the
//      network, and the Run button only ever showed the offline banner;
//   2. offline / air-gapped learners can't reach a CDN at all;
//   3. allowing a public CDN to inject script into this origin is supply-chain
//      surface we don't need now that the bytes ship with the image.
// The assets come from the pinned npm package and are copied into
// public/pyodide/ at build time. VITE_PYODIDE_URL can repoint this, but it
// should stay same-origin — anything else reintroduces both problems above.
const PYODIDE_BASE =
  (typeof import.meta !== 'undefined' && import.meta.env?.VITE_PYODIDE_URL) || '/pyodide/'

/**
 * Candidate bases, most-preferred first, deduped.
 *
 * Kept as a list (rather than collapsed to a single string) because the loader
 * below iterates it, and because the offline tests assert that every entry is
 * same-origin — that assertion is what stops a CDN being quietly reintroduced.
 */
export function pyodideSources() {
  return [PYODIDE_BASE].filter((v, i, a) => v && a.indexOf(v) === i)
}

import { startSandbox } from './isolatedRunner'

export { PYODIDE_VERSION }

// Loads Pyodide once, then runs one program at a time.
const WORKER_SRC = `
let pyodide = null;
const handle = async ({ id, base, source }, reply) => {
  if (!pyodide) {
    try {
      importScripts(base + 'pyodide.js');
      pyodide = await self.loadPyodide({ indexURL: base });
    } catch (err) {
      reply({ id, type: 'missing', error: String(err && err.message || err) });
      return;
    }
  }
  reply({ id, type: 'ready' });
  let out = '';
  let errors = '';
  pyodide.setStdout({ batched: (s) => { out += s + '\\n'; } });
  pyodide.setStderr({ batched: (s) => { errors += s + '\\n'; } });
  try {
    const value = await pyodide.runPythonAsync(source);
    reply({ id, type: 'done', ok: true, stdout: out, stderr: errors, value: typeof value === 'string' ? value : '' });
  } catch (err) {
    reply({ id, type: 'done', ok: false, stdout: out, stderr: errors, error: String(err && err.message || err) });
  }
};
`

export const LOAD_TIMEOUT_MS = 90000
export const RUN_TIMEOUT_MS = 10000

let sandbox = null
let pending = null // the run waiting for the sandbox's replies
let queue = Promise.resolve()
let runs = 0

function stopSandbox() {
  sandbox?.dispose()
  sandbox = null
}

function execute(source, timeoutMs) {
  return new Promise((resolve) => {
    const id = ++runs
    let timer = null
    const done = (result, keep) => {
      clearTimeout(timer)
      pending = null
      if (!keep) stopSandbox() // the next run starts a clean one
      resolve(result)
    }
    const arm = (ms, result) => {
      clearTimeout(timer)
      timer = setTimeout(() => done(result, false), ms)
    }
    try {
      const base = new URL(pyodideSources()[0], window.location.href).href
      pending = {
        onError: (error) => done({ type: 'missing', error }, false),
        onMessage: (message) => {
          if (message?.id !== id) return
          if (message.type === 'ready') arm(timeoutMs, { type: 'timeout' })
          else done(message, message.type === 'done')
        },
      }
      sandbox ||= startSandbox(WORKER_SRC, {
        runtime: base,
        onMessage: (m) => pending?.onMessage(m),
        onError: (e) => pending?.onError(e),
      })
      arm(LOAD_TIMEOUT_MS, { type: 'missing', error: 'timed out' })
      sandbox.post({ id, base, source })
    } catch (err) {
      done({ type: 'missing', error: String(err.message || err) }, false)
    }
  })
}

function enqueue(source, timeoutMs) {
  const next = queue.then(() => execute(source, timeoutMs))
  queue = next.catch(() => {})
  return next
}

const timedOutMessage = (ms) => `Execution timed out after ${Math.round(ms / 1000)}s (possible infinite loop).`

/**
 * Run Python source and capture stdout/stderr.
 * Returns { ok, stdout, stderr, error, runtimeMissing, timedOut }.
 *
 * `runtimeMissing` distinguishes "the Pyodide runtime never loaded" from "your
 * code threw". Callers surface an explicit banner for the former — without that
 * flag a learner only saw a stderr line and had no way to tell the runtime
 * never loaded at all.
 */
export async function runPython(source, { timeoutMs = RUN_TIMEOUT_MS } = {}) {
  const res = await enqueue(source, timeoutMs)
  if (res.type === 'missing') {
    return {
      ok: false,
      runtimeMissing: true,
      stdout: '',
      stderr: '',
      error: 'Python runtime could not be loaded (check your connection). You can still submit — the server will run your code.',
    }
  }
  if (res.type === 'timeout') {
    return { ok: false, timedOut: true, stdout: '', stderr: '', error: timedOutMessage(timeoutMs) }
  }
  return { ok: res.ok, stdout: res.stdout, stderr: res.stderr, error: res.error || '' }
}

/**
 * Run the user's Python plus a list of VISIBLE tests, in-browser, for instant
 * feedback. Each test is {name, code}; a test passes if its snippet runs
 * without raising. Returns { ok, results:[{name,passed,message}], stdout, error }.
 *
 * This mirrors the backend grader's contract so the visible-test panel matches
 * what the server will independently re-verify.
 */
export async function runPythonTests(source, tests, { timeoutMs = RUN_TIMEOUT_MS } = {}) {
  const payload = JSON.stringify(
    (tests || []).map((t, i) => ({ name: t.name || `test_${i}`, code: t.code || '' }))
  )

  const harness = `
import json, traceback, io, sys
_USER_SRC = ${JSON.stringify(source)}
_TESTS = json.loads(${JSON.stringify(payload)})
_g = {'__name__': '__fixitlab__'}
_out = io.StringIO()
_results = []
_compile_error = None
_old = sys.stdout
sys.stdout = _out
try:
    exec(compile(_USER_SRC, '<solution>', 'exec'), _g)
except Exception:
    _compile_error = traceback.format_exc(limit=3)
for _t in _TESTS:
    if _compile_error is not None:
        _results.append({'name': _t['name'], 'passed': False, 'message': 'solution failed to load'})
        continue
    _local = dict(_g)
    try:
        exec(compile(_t['code'], '<test>', 'exec'), _local)
        _results.append({'name': _t['name'], 'passed': True, 'message': ''})
    except AssertionError as _e:
        _results.append({'name': _t['name'], 'passed': False, 'message': str(_e) or 'assertion failed'})
    except Exception:
        _line = traceback.format_exc(limit=2).strip().splitlines()
        _results.append({'name': _t['name'], 'passed': False, 'message': _line[-1] if _line else 'error'})
sys.stdout = _old
json.dumps({'compile_error': _compile_error, 'results': _results, 'stdout': _out.getvalue()})
`
  const res = await enqueue(harness, timeoutMs)
  if (res.type === 'missing') {
    return { ok: false, runtimeMissing: true, results: [], stdout: '', error: 'Python runtime unavailable.' }
  }
  if (res.type === 'timeout') return { ok: false, timedOut: true, results: [], stdout: '', error: timedOutMessage(timeoutMs) }
  if (!res.ok) return { ok: false, results: [], stdout: '', error: res.error }
  try {
    const verdict = JSON.parse(res.value)
    return {
      ok: !verdict.compile_error,
      results: verdict.results || [],
      stdout: verdict.stdout || '',
      error: verdict.compile_error || '',
    }
  } catch (err) {
    return { ok: false, results: [], stdout: '', error: String(err && err.message ? err.message : err) }
  }
}
