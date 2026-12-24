// Download counts in a Redis hash, over the Upstash REST API (no dependencies).
// Vercel Marketplace "Upstash for Redis" sets KV_REST_API_URL and KV_REST_API_TOKEN;
// a database created directly at Upstash uses the UPSTASH_REDIS_REST_* names.
// Only two-letter country codes, platform names and the first counting date are stored.
const PREFIX = 'fixitlab:downloads:'

function config(env = process.env) {
  const url = env.KV_REST_API_URL || env.UPSTASH_REDIS_REST_URL
  const token = env.KV_REST_API_TOKEN || env.UPSTASH_REDIS_REST_TOKEN
  return url && token && /^https:\/\//.test(url) ? { url: url.replace(/\/+$/, ''), token } : null
}

async function pipeline(cfg, commands) {
  const r = await fetch(`${cfg.url}/pipeline`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${cfg.token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(commands),
    signal: AbortSignal.timeout(1500),
  })
  if (!r.ok) throw new Error(`store ${r.status}`)
  const out = await r.json()
  if (!Array.isArray(out) || out.some((x) => x.error)) throw new Error('store command failed')
  return out.map((x) => x.result)
}

module.exports = { PREFIX, config, pipeline }
