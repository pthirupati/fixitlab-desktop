// Tests for the site's serverless functions:  node --test site-src/api.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const download = require('../site/api/download.js')
const reach = require('../site/api/reach.js')
const manifest = require('../site/manifest.json')
const ENV = ['BLOB_READ_WRITE_TOKEN', 'BLOB_STORE_ID']

// An in-memory stand-in for the Blob store, with the same version check on writes.
const store = require('../site/api/_store.js')
function fakeStore({ fail = false } = {}) {
  const fake = { file: null, version: 0, writes: 0 }
  Object.defineProperty(fake, 'data', { get: () => (fake.file ? JSON.parse(fake.file) : null) })
  fake.get = async () => {
    if (fail) throw new Error('down')
    return fake.file && { stream: new Response(fake.file).body, blob: { etag: `v${fake.version}` } }
  }
  fake.put = async (path, body, opts) => {
    if (fail) throw new Error('down')
    assert.equal(opts.access, 'private')
    if (fake.file && opts.ifMatch !== `v${fake.version}`) throw new Error('precondition failed')
    fake.file = body
    fake.version += 1
    fake.writes += 1
  }
  return fake
}

async function call(handler, url, { method = 'GET', headers = {}, store: fake } = {}) {
  const saved = ENV.map((k) => process.env[k])
  const real = { ...store.client }
  ENV.forEach((k) => delete process.env[k])
  if (fake) {
    process.env.BLOB_READ_WRITE_TOKEN = 'test'
    Object.assign(store.client, { get: fake.get, put: fake.put })
  }
  const res = { headers: {}, statusCode: 200, body: '', setHeader(k, v) { this.headers[k.toLowerCase()] = v }, end(b) { this.body = b || '' } }
  const quiet = console.error
  console.error = () => {}
  try {
    await handler({ method, url, headers }, res)
  } finally {
    console.error = quiet
    Object.assign(store.client, real)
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
  assert.equal(store.writes, 0)
})

test('records only country, platform and the first date', async () => {
  const store = fakeStore()
  await call(download, '/api/download?platform=mac-arm64', { headers: CLICK, store })
  await call(download, '/api/download?platform=mac-arm64', { headers: CLICK, store })
  assert.deepEqual(store.data.country, { IN: 2 })
  assert.deepEqual(store.data.platform, { 'mac-arm64': 2 })
  assert.match(store.data.since, /^\d{4}-\d{2}-\d{2}$/)
  assert.ok(!store.file.includes('203.0.113.9') && !store.file.includes('secret-agent'))
  assert.deepEqual(Object.keys(store.data).sort(), ['country', 'platform', 'since'])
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
  assert.equal(store.writes, 0)
  assert.equal((await call(download, '/api/download?platform=linux-x64', { method: 'POST', store })).statusCode, 405)
})

test('still redirects when there is no store or the store fails', async () => {
  for (const store of [undefined, fakeStore({ fail: true })]) {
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
  store.file = JSON.stringify({ ...store.data, country: { ...store.data.country, junk: 5 } })
  const body = JSON.parse((await call(reach, '/api/reach', { store })).body)
  assert.deepEqual(body.countries, { IN: 1 })
  assert.equal(body.configured, true)
  assert.equal((await call(reach, '/api/reach', { method: 'POST' })).statusCode, 405)
  const down = await call(reach, '/api/reach', { store: fakeStore({ fail: true }) })
  assert.equal(down.statusCode, 503)
  assert.ok(!down.body.includes('token'))
})

test('two downloads at the same moment are both counted', async () => {
  const fake = fakeStore()
  await call(download, '/api/download?platform=win-x64', { headers: CLICK, store: fake })
  process.env.BLOB_READ_WRITE_TOKEN = 'test'
  const real = { ...store.client }
  Object.assign(store.client, { get: fake.get, put: fake.put })
  try {
    await Promise.all([store.add('US', 'win-x64'), store.add('DE', 'linux-x64')])
  } finally {
    Object.assign(store.client, real)
    delete process.env.BLOB_READ_WRITE_TOKEN
  }
  assert.deepEqual(fake.data.country, { IN: 1, US: 1, DE: 1 })
})
