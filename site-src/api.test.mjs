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
