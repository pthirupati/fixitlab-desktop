// GET /api/download?platform=win-x64[&v=0.1.4]
// Counts the download by country, then redirects to the installer on GitHub.
// The target is built from fixed parts, so this cannot be used to redirect anywhere else.
// Nothing about the visitor is stored: no IP address, cookie or identifier.
const manifest = require('../manifest.json')
const { PREFIX, config, pipeline } = require('./_store')

const RELEASES = 'https://github.com/pthirupati/fixitlab-desktop/releases/download'
const EXT = new Map([['mac-arm64', 'dmg'], ['mac-x64', 'dmg'], ['win-x64', 'exe'], ['linux-x64', 'AppImage']])
const VERSION = /^\d{1,3}\.\d{1,3}\.\d{1,3}$/

function target(platform, version) {
  const ext = EXT.get(platform)
  if (!ext || !VERSION.test(version)) return null
  return `${RELEASES}/v${version}/FixItLab-${version}-${platform}.${ext}`
}

// Count only real clicks on this website: not other sites, scripts, prefetchers,
// or browsers that ask not to be tracked.
function countable(req) {
  const h = req.headers || {}
  return req.method === 'GET'
    && h['sec-fetch-site'] === 'same-origin'
    && !/prefetch|prerender/i.test(`${h['sec-purpose'] || ''} ${h.purpose || ''}`)
    && h['sec-gpc'] !== '1'
    && h.dnt !== '1'
}

function countryOf(req) {
  const c = String((req.headers || {})['x-vercel-ip-country'] || '').toUpperCase()
  return /^[A-Z]{2}$/.test(c) && c !== 'XX' ? c : null
}

async function record(req, platform) {
  const cfg = config()
  const country = countryOf(req)
  if (!cfg || !country || !countable(req)) return
  await pipeline(cfg, [
    ['HINCRBY', `${PREFIX}country`, country, '1'],
    ['HINCRBY', `${PREFIX}platform`, platform, '1'],
    ['SETNX', `${PREFIX}since`, new Date().toISOString().slice(0, 10)],
  ])
}

module.exports = async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store')
  res.setHeader('X-Robots-Tag', 'noindex')
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.statusCode = 405
    res.setHeader('Allow', 'GET, HEAD')
    return res.end()
  }
  const query = new URL(req.url, 'http://localhost').searchParams
  const platform = query.get('platform')
  const url = target(platform, query.get('v') || String(manifest.app.version))
  if (url) {
    // A storage problem must never stop a download.
    try { await record(req, platform) } catch (e) { console.error('download count failed:', e.message) }
  }
  res.statusCode = 302
  res.setHeader('Location', url || '/download')
  res.end()
}
module.exports.target = target
