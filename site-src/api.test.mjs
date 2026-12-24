// Tests for the site's serverless functions:  node --test site-src/api.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const download = require('../site/api/download.js')
const reach = require('../site/api/reach.js')
const manifest = require('../site/manifest.json')
const ENV = ['KV_REST_API_URL', 'KV_REST_API_TOKEN', 'UPSTASH_REDIS_REST_URL', 'UPSTASH_REDIS_REST_TOKEN']

// An in-memory stand-in for the Upstash REST pipeline.
function fakeStore() {
  const db = {}
  const calls = []
  return {
    db,
    calls,
    fetch: async (url, opts) => {
      calls.push(url)
      const results = JSON.parse(opts.body).map(([cmd, key, field]) => {
        if (cmd === 'HINCRBY') { db[key] ??= {}; db[key][field] = (db[key][field] || 0) + 1; return { result: db[key][field] } }
        if (cmd === 'SETNX') { db[key] ??= field; return { result: 1 } }
        if (cmd === 'GET') return { result: db[key] ?? null }
        if (cmd === 'HGETALL') return { result: Object.entries(db[key] || {}).flatMap(([k, v]) => [k, String(v)]) }
        return { error: 'unknown command' }
      })
      return { ok: true, json: async () => results }
    },
  }
}

async function call(handler, url, { method = 'GET', headers = {}, store } = {}) {
  const saved = ENV.map((k) => process.env[k])
  const realFetch = globalThis.fetch
  ENV.forEach((k) => delete process.env[k])
  if (store) {
    process.env.KV_REST_API_URL = 'https://store.example'
    process.env.KV_REST_API_TOKEN = 'token'
    globalThis.fetch = store.fetch
  }
  const res = { statusCode: 200, headers: {}, body: '', setHeader(k, v) { this.headers[k.toLowerCase()] = v }, end(b) { this.body = b || '' } }
  try {
    await handler({ url, method, headers }, res)
  } finally {
    globalThis.fetch = realFetch
    ENV.forEach((k, i) => { if (saved[i] === undefined) delete process.env[k]; else process.env[k] = saved[i] })
  }
  return res
}

const CLICK = { 'sec-fetch-site': 'same-origin', 'x-vercel-ip-country': 'IN', 'x-forwarded-for': '203.0.113.9', 'user-agent': 'secret-agent' }
const RELEASES = 'https://github.com/pthirupati/fixitlab-desktop/releases/download'

test('redirects each platform to the current release, matching the update manifest', async () => {
  for (const [platform, url] of Object.entries(manifest.app.downloads)) {
    const res = await call(download, `/api/download?platform=${platform}`)
    assert.equal(res.statusCode, 302)
    assert.equal(res.headers.location, url)
    assert.equal(res.headers['cache-control'], 'no-store')
  }
})

test('accepts a specific version', async () => {
  const res = await call(download, '/api/download?platform=win-x64&v=9.8.7')
  assert.equal(res.headers.location, `${RELEASES}/v9.8.7/FixItLab-9.8.7-win-x64.exe`)
})

test('never redirects off the allow-list, and counts nothing for bad input', async () => {
  const store = fakeStore()
  const bad = [
    '', '?platform=', '?platform=__proto__', '?platform=constructor', '?platform=https://evil.example',
    '?platform=win-x64&v=../../../../evil', '?platform=win-x64&v=1.2.3%2F..%2Fx', '?platform=win-x64&v=1.2.3%0d%0aX:y',
    '?platform=win-x64%2F..', '?url=https://evil.example',
  ]
  for (const q of bad) {
    const res = await call(download, `/api/download${q}`, { headers: CLICK, store })
    assert.equal(res.headers.location, '/download', q)
  }
  assert.equal(store.calls.length, 0)
})

test('records only country, platform and the first date', async () => {
  const store = fakeStore()
  await call(download, '/api/download?platform=mac-arm64', { headers: CLICK, store })
  await call(download, '/api/download?platform=mac-arm64', { headers: CLICK, store })
  assert.deepEqual(store.db['fixitlab:downloads:country'], { IN: 2 })
  assert.deepEqual(store.db['fixitlab:downloads:platform'], { 'mac-arm64': 2 })
  assert.match(store.db['fixitlab:downloads:since'], /^\d{4}-\d{2}-\d{2}$/)
  const everything = JSON.stringify(store.db)
  assert.ok(!everything.includes('203.0.113.9') && !everything.includes('secret-agent'))
  assert.equal(Object.keys(store.db).length, 3)
})

test('does not count prefetches, other sites, scripts, opt-outs, HEAD or unknown countries', async () => {
  const store = fakeStore()
  const skipped = [
    { headers: { ...CLICK, 'sec-fetch-site': 'cross-site' } },
    { headers: { 'x-vercel-ip-country': 'IN' } },
    { headers: { ...CLICK, 'sec-purpose': 'prefetch' } },
    { headers: { ...CLICK, 'sec-gpc': '1' } },
    { headers: { ...CLICK, dnt: '1' } },
    { headers: { ...CLICK, 'x-vercel-ip-country': '' } },
    { headers: { ...CLICK, 'x-vercel-ip-country': 'XX' } },
    { headers: { ...CLICK, 'x-vercel-ip-country': '<b>' } },
    { headers: CLICK, method: 'HEAD' },
  ]
  for (const options of skipped) {
    const res = await call(download, '/api/download?platform=linux-x64', { ...options, store })
    assert.equal(res.statusCode, 302)
  }
  assert.equal(store.calls.length, 0)
  assert.equal((await call(download, '/api/download?platform=linux-x64', { method: 'POST', store })).statusCode, 405)
})

test('still redirects when there is no store or the store fails', async () => {
  for (const store of [undefined, { fetch: async () => { throw new Error('down') } }, { fetch: async () => ({ ok: false, status: 500 }) }]) {
    const res = await call(download, '/api/download?platform=win-x64', { headers: CLICK, store })
    assert.equal(res.statusCode, 302)
    assert.ok(res.headers.location.startsWith(RELEASES))
  }
})

test('reach reports only recorded aggregates', async () => {
  assert.deepEqual(JSON.parse((await call(reach, '/api/reach')).body), { configured: false, countries: {}, since: null })
  const store = fakeStore()
  assert.deepEqual(JSON.parse((await call(reach, '/api/reach', { store })).body).countries, {})
  await call(download, '/api/download?platform=win-x64', { headers: CLICK, store })
  store.db['fixitlab:downloads:country'].junk = 5
  const body = JSON.parse((await call(reach, '/api/reach', { store })).body)
  assert.deepEqual(body.countries, { IN: 1 })
  assert.equal(body.configured, true)
  assert.equal((await call(reach, '/api/reach', { method: 'POST' })).statusCode, 405)
  const down = await call(reach, '/api/reach', { store: { fetch: async () => { throw new Error('down') } } })
  assert.equal(down.statusCode, 503)
  assert.ok(!down.body.includes('token'))
})
