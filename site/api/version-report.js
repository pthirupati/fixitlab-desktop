// Opt-in version counts.
//   POST {"version":"1.5.0","os":"macos"}  adds one to this month's count. The one report after an update may
//        also carry "from":"1.4.0", counted as one upgrade. Nothing else is accepted.
//   GET  returns the counts for this month and the eleven before it.
// Only the counts are stored: no IP address, header or identifier is read into storage or logged.
// Storage is Redis over its REST API (Upstash, from the Vercel Marketplace). Without the two
// environment variables the endpoint stores nothing and says so.
const manifest = require('../manifest.json')

const VERSION = /^\d{1,3}\.\d{1,3}\.\d{1,3}$/
const OS = new Set(['macos', 'windows', 'linux'])
const MAX_BODY = 200
// Caps what a script posting in a loop can add, and what it costs in storage commands.
const DAILY_CAP = 5000
const KEEP_SECONDS = 400 * 24 * 60 * 60
const MONTHS = 12
let fullDay = ''

const released = () => new Set([manifest.app, ...(manifest.versions || [])].map((r) => String(r.version)))

function store() {
  const url = process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL
  const token = process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN
  if (!url || !token) return null
  return async (commands) => {
    const res = await fetch(`${url}/pipeline`, {
      method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: JSON.stringify(commands), signal: AbortSignal.timeout(4000),
    })
    const out = res.ok ? await res.json() : null
    if (!Array.isArray(out) || out.some((r) => r.error)) throw new Error('storage error')
    return out.map((r) => r.result)
  }
}

async function readBody(req) {
  let body = req.body // Vercel parses it; reading it throws on bad JSON
  if (body === undefined) {
    body = ''
    for await (const chunk of req) {
      body += chunk
      if (body.length > MAX_BODY) return null
    }
  }
  if (typeof body === 'string' || Buffer.isBuffer(body)) {
    if (body.length > MAX_BODY) return null
    body = JSON.parse(body)
  }
  return body
}

const newer = (a, b) => a.localeCompare(b, 'en', { numeric: true }) > 0

function valid(body) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return false
  const keys = Object.keys(body).sort().join()
  if (keys !== 'os,version' && keys !== 'from,os,version') return false
  if ('from' in body && !(typeof body.from === 'string' && VERSION.test(body.from) && newer(body.version, body.from))) return false
  return typeof body.version === 'string' && VERSION.test(body.version) && released().has(body.version) && OS.has(body.os)
}

function send(res, status, data) {
  res.statusCode = status
  if (!data) return res.end()
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.end(JSON.stringify(data))
}

async function record(req, res, redis, now) {
  // The app sends neither header; browsers always send one of them with a cross-site POST.
  if (req.headers.origin || req.headers['sec-fetch-site']) return send(res, 403)
  if (!/^application\/json\b/.test(req.headers['content-type'] || '')) return send(res, 415)
  let body
  try {
    body = await readBody(req)
  } catch {
    return send(res, 400)
  }
  if (!valid(body)) return send(res, 400)
  if (!redis) return send(res, 503)
  const day = now.toISOString().slice(0, 10)
  if (fullDay === day) return send(res, 429)
  const [today] = await redis([['INCR', `vr:day:${day}`], ['EXPIRE', `vr:day:${day}`, 172800]])
  if (today > DAILY_CAP) {
    fullDay = day
    return send(res, 429)
  }
  const month = `vr:${day.slice(0, 7)}`
  const commands = [['HINCRBY', month, `${body.version}|${body.os}`, 1]]
  // A version no longer listed (a withdrawn release) still counts as a report, just not as an upgrade.
  if (body.from && released().has(body.from)) commands.push(['HINCRBY', month, `up|${body.from}|${body.version}`, 1])
  await redis([...commands, ['EXPIRE', month, KEEP_SECONDS]])
  return send(res, 204)
}

function summarise(month, flat) {
  const versions = new Map()
  const upgrades = []
  // HGETALL answers [field, value, field, value, ...]
  for (let i = 0; i + 1 < (flat || []).length; i += 2) {
    const parts = String(flat[i]).split('|')
    const n = Number(flat[i + 1])
    if (!(n > 0)) continue
    if (parts[0] === 'up') {
      if (VERSION.test(parts[1]) && VERSION.test(parts[2])) upgrades.push({ from: parts[1], to: parts[2], count: n })
      continue
    }
    const [version, os] = parts
    if (!VERSION.test(version) || !OS.has(os)) continue
    const v = versions.get(version) || { version, count: 0, os: {} }
    v.count += n
    v.os[os] = n
    versions.set(version, v)
  }
  const byVersion = (a, b) => b.localeCompare(a, 'en', { numeric: true })
  const list = [...versions.values()].sort((a, b) => byVersion(a.version, b.version))
  upgrades.sort((a, b) => byVersion(a.to, b.to) || byVersion(a.from, b.from))
  return { month, total: list.reduce((t, v) => t + v.count, 0), versions: list, upgrades }
}

async function totals(res, redis, now) {
  res.setHeader('Cache-Control', 'public, max-age=300, s-maxage=3600')
  if (!redis) return send(res, 200, { configured: false, months: [] })
  const months = Array.from({ length: MONTHS }, (_, back) => back).map((back) => new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - back, 1)).toISOString().slice(0, 7))
  const results = await redis(months.map((m) => ['HGETALL', `vr:${m}`]))
  return send(res, 200, { configured: true, months: months.map((m, i) => summarise(m, results[i])) })
}

module.exports = async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store')
  res.setHeader('X-Robots-Tag', 'noindex')
  if (!['GET', 'HEAD', 'POST'].includes(req.method)) {
    res.setHeader('Allow', 'GET, HEAD, POST')
    return send(res, 405)
  }
  try {
    const now = new Date()
    return await (req.method === 'POST' ? record(req, res, store(), now) : totals(res, store(), now))
  } catch {
    res.setHeader('Cache-Control', 'no-store')
    return send(res, 502)
  }
}
