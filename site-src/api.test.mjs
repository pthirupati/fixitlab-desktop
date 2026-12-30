// Tests for the site's serverless function:  node --test site-src/api.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const download = require('../site/api/download.js')
const manifest = require('../site/manifest.json')
const RELEASES = 'https://github.com/pthirupati/fixitlab-desktop/releases/download'

async function call(handler, url, { method = 'GET', headers = {} } = {}) {
  const res = { headers: {}, statusCode: 200, body: '', setHeader(k, v) { this.headers[k.toLowerCase()] = v }, end(b) { this.body = b || '' } }
  await handler({ method, url, headers }, res)
  return res
}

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

test('never redirects off the allow-list', async () => {
  const bad = [
    '', '?platform=', '?platform=__proto__', '?platform=constructor', '?platform=https://evil.example',
    '?platform=win-x64&v=../../../../evil', '?platform=win-x64&v=1.2.3%2F..%2Fx', '?platform=win-x64&v=1.2.3%0d%0aX:y',
    '?platform=win-x64%2F..', '?url=https://evil.example',
  ]
  for (const q of bad) {
    const res = await call(download, `/api/download${q}`)
    assert.equal(res.headers.location, '/download', q)
  }
  assert.equal((await call(download, '/api/download?platform=linux-x64', { method: 'POST' })).statusCode, 405)
})

const fs = require('node:fs')
const path = require('node:path')
const SITE = path.join(path.dirname(new URL(import.meta.url).pathname), '..', 'site')
const read = (file) => fs.readFileSync(path.join(SITE, file), 'utf8')
const pages = fs.readdirSync(SITE).filter((f) => f.endsWith('.html'))
const exists = (href) => {
  const name = href.split(/[?#]/)[0].replace(/^\//, '') || 'index'
  return fs.existsSync(path.join(SITE, name)) || fs.existsSync(path.join(SITE, `${name}.html`))
}

test('every internal link in the navigation and the pages points at something that exists', () => {
  const nav = JSON.parse(fs.readFileSync(path.join(SITE, '..', 'site-src', 'src', 'nav.json'), 'utf8'))
  const links = [...nav.primary, ...nav.secondary, ...nav.legal, ...nav.footer.flatMap((c) => c[1])].map((l) => l[0])
  for (const page of pages) links.push(...[...read(page).matchAll(/(?:href|src)="(\/[^"]*)"/g)].map((m) => m[1]))
  const missing = [...new Set(links)].filter((l) => !l.startsWith('/api/') && !exists(l))
  assert.deepEqual(missing, [])
})

test('no download map or download counting is left in the site', () => {
  const files = [...pages, 'assets/main.js', 'app.js', 'site.js', 'releases.js']
  for (const file of files) {
    assert.doesNotMatch(read(file), /global reach|download statistics|release statistics|downloads so far|data-dl-total|counts downloads|\/map\/world|\/api\/reach/i, file)
  }
})

test('the published counts agree with each other and with the app version', () => {
  const stats = JSON.parse(read('data/stats.json'))
  const technologies = JSON.parse(read('data/technologies.json'))
  const sum = (key) => technologies.reduce((n, t) => n + t[key], 0)
  assert.equal(sum('count'), stats.scenarios)
  assert.equal(sum('scored'), stats.scored)
  assert.equal(stats.scored + stats.practice, stats.scenarios)
  assert.equal(JSON.parse(read('data/projects.json')).length, stats.projects)
  for (const t of technologies) assert.equal(JSON.parse(read(`data/scenarios/${t.slug}.json`)).length, t.count, t.slug)
  const app = JSON.parse(fs.readFileSync(path.join(SITE, '..', 'desktop-app', 'package.json'), 'utf8'))
  assert.equal(stats.app_version, app.version, 'rebuild site/data for this app version')
})

const report = require('../site/api/version-report.js')
const JSON_TYPE = { 'content-type': 'application/json' }
const post = async (body, headers = JSON_TYPE) => {
  const res = { headers: {}, statusCode: 200, body: '', setHeader(k, v) { this.headers[k.toLowerCase()] = v }, end(b) { this.body = b || '' } }
  await report({ method: 'POST', url: '/api/version-report', headers, body }, res)
  return res
}

// A stand-in for the Redis REST pipeline, holding only what it was asked to store.
function fakeRedis() {
  const data = new Map()
  const commands = []
  const run = ([cmd, key, field, by]) => {
    if (cmd === 'INCR') return data.set(key, (data.get(key) || 0) + 1).get(key)
    if (cmd === 'EXPIRE') return 1
    if (cmd === 'HGETALL') return Object.entries(data.get(key) || {}).flatMap(([f, n]) => [f, String(n)])
    const hash = data.get(key) || {}
    hash[field] = (hash[field] || 0) + by
    data.set(key, hash)
    return hash[field]
  }
  const fetch = async (url, init) => {
    const sent = JSON.parse(init.body)
    commands.push(...sent)
    return { ok: true, json: async () => sent.map((c) => ({ result: run(c) })) }
  }
  return { data, commands, fetch }
}

async function withStore(redis, run) {
  const before = globalThis.fetch
  Object.assign(process.env, { KV_REST_API_URL: 'https://redis.invalid', KV_REST_API_TOKEN: 't' })
  globalThis.fetch = redis.fetch
  try {
    await run()
  } finally {
    globalThis.fetch = before
    delete process.env.KV_REST_API_URL
    delete process.env.KV_REST_API_TOKEN
  }
}

const good = { version: manifest.app.version, os: 'macos' }

test('version report: without storage it stores nothing and says so', async () => {
  assert.equal((await post(good)).statusCode, 503)
  const res = await call(report, '/api/version-report')
  assert.deepEqual(JSON.parse(res.body), { configured: false, months: [] })
})

test('version report: accepts exactly a released version and a known system', async () => {
  const redis = fakeRedis()
  await withStore(redis, async () => {
    const bad = [null, [], 'x', '{', {}, { version: good.version }, { ...good, id: 'abc' }, { ...good, os: 'beos' },
      { ...good, version: '9.9.9' }, { ...good, version: 'v1' }, { ...good, version: [good.version] }, 'a'.repeat(500)]
    for (const body of bad) assert.equal((await post(body)).statusCode, 400, JSON.stringify(body))
    assert.equal((await post(good, { ...JSON_TYPE, origin: 'https://evil.example' })).statusCode, 403)
    assert.equal((await post(good, {})).statusCode, 415)
    assert.equal((await call(report, '/api/version-report', { method: 'PUT' })).statusCode, 405)
    assert.equal(redis.commands.length, 0)
  })
})

test('version report: counts, stores nothing about the sender, and reads back', async () => {
  const redis = fakeRedis()
  await withStore(redis, async () => {
    const headers = { ...JSON_TYPE, 'x-forwarded-for': '203.0.113.9', 'user-agent': 'FixItLab-Desktop' }
    assert.equal((await post(good, headers)).statusCode, 204)
    assert.equal((await post(JSON.stringify(good), headers)).statusCode, 204)
    assert.equal((await post({ ...good, os: 'linux' }, headers)).statusCode, 204)
    assert.doesNotMatch(JSON.stringify(redis.commands), /203\.0\.113|FixItLab/)
    const out = JSON.parse((await call(report, '/api/version-report')).body)
    assert.equal(out.months.length, 2)
    assert.equal(out.months[0].total, 3)
    assert.deepEqual(out.months[0].versions, [{ version: good.version, count: 3, os: { macos: 2, linux: 1 } }])
    assert.equal(out.months[1].total, 0)
  })
})

test('version report: a storage failure is a 502, and the daily cap stops counting', async () => {
  await withStore({ fetch: async () => { throw new Error('down') } }, async () => {
    assert.equal((await post(good)).statusCode, 502)
  })
  const redis = fakeRedis()
  redis.data.set(`vr:day:${new Date().toISOString().slice(0, 10)}`, 5000)
  await withStore(redis, async () => {
    assert.equal((await post(good)).statusCode, 429)
    assert.equal(redis.commands.filter((c) => c[0] === 'HINCRBY').length, 0)
  })
})
