// GET /api/reach: downloads started from this website, by country. Aggregates only.
const { PREFIX, config, pipeline } = require('./_store')

// HGETALL returns [field, value, field, value, ...]
function counts(flat, pattern) {
  const out = {}
  for (let i = 0; i + 1 < (flat || []).length; i += 2) {
    const n = Number(flat[i + 1])
    if (pattern.test(flat[i]) && Number.isInteger(n) && n > 0) out[flat[i]] = n
  }
  return out
}

module.exports = async function handler(req, res) {
  const send = (status, body, cache) => {
    res.statusCode = status
    res.setHeader('Content-Type', 'application/json; charset=utf-8')
    res.setHeader('Cache-Control', cache)
    res.end(JSON.stringify(body))
  }
  if (req.method !== 'GET') {
    res.setHeader('Allow', 'GET')
    return send(405, { error: 'method not allowed' }, 'no-store')
  }
  const cfg = config()
  if (!cfg) return send(200, { configured: false, countries: {}, since: null }, 'public, max-age=60, s-maxage=300')
  try {
    const [country, since] = await pipeline(cfg, [['HGETALL', `${PREFIX}country`], ['GET', `${PREFIX}since`]])
    return send(200, { configured: true, countries: counts(country, /^[A-Z]{2}$/), since: since || null }, 'public, max-age=60, s-maxage=300')
  } catch (e) {
    console.error('reach read failed:', e.message)
    return send(503, { error: 'temporarily unavailable' }, 'no-store')
  }
}
