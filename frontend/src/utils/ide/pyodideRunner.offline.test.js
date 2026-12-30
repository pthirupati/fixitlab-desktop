// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

/**
 * Pyodide must be served from OUR OWN ORIGIN, with no CDN fallback.
 *
 * This started as an offline bug but was really a production one: the runtime
 * used to load from cdn.jsdelivr.net, and gateway/nginx.prod.conf ships
 *   script-src 'self' 'unsafe-inline' 'unsafe-eval' https://checkout.razorpay.com
 * which does not list jsdelivr on script-src OR connect-src. The browser refused
 * the tag before any request went out, so the "Run" button never worked in prod —
 * it only ever showed the "runtime could not be loaded" banner.
 *
 * The fix is to ship the pinned runtime ourselves (see
 * frontend/scripts/vendor-assets.mjs), NOT to widen the CSP — allowing a public
 * CDN to inject script into this origin is a supply-chain regression.
 *
 * These tests therefore guard two things: that no off-origin source can creep
 * back in, and that the loader still degrades gracefully when the assets are
 * missing.
 */

const HERE = dirname(fileURLToPath(import.meta.url))
const SRC = readFileSync(join(HERE, 'pyodideRunner.js'), 'utf8')

/**
 * The module with comments removed.
 *
 * The comments deliberately explain the CDN history, so a naive scan of the raw
 * file would flag its own documentation. What matters is that no CDN survives in
 * code the browser actually runs.
 */
const CODE = SRC.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')

// The sandbox needs a real browser, so it is replaced here: `reply` decides what a run gets back.
const sandbox = vi.hoisted(() => ({ started: [], posted: [], disposed: 0, reply: null }))
vi.mock('./isolatedRunner', () => ({
  startSandbox: (body, { runtime, onMessage }) => {
    sandbox.started.push(runtime)
    return {
      post: (job) => {
        sandbox.posted.push(job)
        for (const message of sandbox.reply(job)) queueMicrotask(() => onMessage({ id: job.id, ...message }))
      },
      dispose: () => { sandbox.disposed += 1 },
    }
  },
}))

async function freshRunner() {
  vi.resetModules()
  return import('./pyodideRunner.js')
}

beforeEach(() => {
  sandbox.started = []
  sandbox.posted = []
  sandbox.disposed = 0
  sandbox.reply = () => [{ type: 'ready' }, { type: 'done', ok: true, stdout: '1\n', stderr: '', value: '' }]
})

afterEach(() => {
  vi.useRealTimers()
})

describe('pyodide source resolution', () => {
  it('exposes at least one source and every one is same-origin', async () => {
    const { pyodideSources } = await freshRunner()
    const sources = pyodideSources()
    expect(sources.length).toBeGreaterThan(0)
    // A relative path is same-origin; anything with a scheme or protocol-relative
    // prefix is not, and would be refused by the production CSP.
    for (const source of sources) {
      expect(source).not.toMatch(/^(https?:)?\/\//)
    }
  })

  it('has no CDN reference in executable code', () => {
    // The strongest regression guard: not "the CDN is last" but "there is no CDN".
    expect(CODE).not.toMatch(/jsdelivr|unpkg|cdnjs/i)
    // And no absolute URL of any kind — a different CDN would be just as bad.
    expect(CODE).not.toMatch(/https?:\/\/[a-z0-9.-]/i)
  })

  it('pins the runtime version to the copy that actually ships', () => {
    // The pin exists so a runtime bump cannot silently change how submitted
    // Python behaves. Tie it to the dependency that vendor-assets.mjs copies, so
    // bumping one without the other fails here rather than in production.
    const pkg = JSON.parse(readFileSync(join(HERE, '../../../package.json'), 'utf8'))
    const installed = pkg.devDependencies.pyodide
    expect(installed).toBe('0.26.2')
    expect(SRC).toContain(`'v${installed}'`)
  })

  it('loads from the self-hosted copy without any off-origin request', async () => {
    const { runPython } = await freshRunner()
    const res = await runPython('print(1)')
    expect(res).toMatchObject({ ok: true, stdout: '1\n' })
    expect(sandbox.started).toEqual([new URL('/pyodide/', window.location.href).href])
  })

  it('reports runtimeMissing instead of throwing when the assets are absent', async () => {
    sandbox.reply = () => [{ type: 'missing', error: '404' }]
    const { runPython } = await freshRunner()
    const res = await runPython('print(1)')
    expect(res.ok).toBe(false)
    expect(res.runtimeMissing).toBe(true)
  })

  it('can retry after a failed load instead of caching the failure', async () => {
    const { runPython } = await freshRunner()
    const good = sandbox.reply
    sandbox.reply = () => [{ type: 'missing', error: '404' }]
    await runPython('print(1)')
    sandbox.reply = good
    expect((await runPython('print(1)')).ok).toBe(true)
    expect(sandbox.started.length).toBe(2)
  })

  it('stops an endless loop and starts a clean runtime for the next run', async () => {
    vi.useFakeTimers()
    const { runPython, RUN_TIMEOUT_MS } = await freshRunner()
    const good = sandbox.reply
    sandbox.reply = () => [{ type: 'ready' }]
    const run = runPython('while True: pass')
    await vi.advanceTimersByTimeAsync(RUN_TIMEOUT_MS + 1)
    expect(await run).toMatchObject({ ok: false, timedOut: true })
    expect(sandbox.disposed).toBe(1)
    sandbox.reply = good
    expect((await runPython('print(1)')).ok).toBe(true)
    expect(sandbox.started.length).toBe(2)
  })
})
