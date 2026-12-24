// GET /api/reach: downloads started from this website, by country. Aggregates only.
const store = require('./_store')

function counts(map) {
  return Object.fromEntries(Object.entries(map || {}).filter(([code, n]) => /^[A-Z]{2}$/.test(code) && Number.isInteger(n) && n > 0))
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
  // Cached at the edge so page views do not use up the free storage allowance.
  const cache = 'public, max-age=60, s-maxage=900'
  if (!store.configured()) return send(200, { configured: false, countries: {}, since: null }, cache)
  try {
    const { data } = await store.read(AbortSignal.timeout(2500))
    return send(200, { configured: true, countries: counts(data.country), since: data.since }, cache)
  } catch (e) {
    console.error('reach read failed:', e.message)
    return send(503, { error: 'temporarily unavailable' }, 'no-store')
  }
}
