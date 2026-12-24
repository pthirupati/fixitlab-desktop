// Download counts kept as one small JSON file in a private Vercel Blob store.
// Only two-letter country codes, platform names and the first counting date are stored.
const blob = require('@vercel/blob')

const PATH = 'downloads.json'
const ATTEMPTS = 4

// Vercel sets one of these when a Blob store is connected to the project.
const configured = (env = process.env) => Boolean(env.BLOB_READ_WRITE_TOKEN || env.BLOB_STORE_ID)

// Replaced by the tests.
const client = { get: blob.get, put: blob.put }

async function read(signal) {
  const found = await client.get(PATH, { access: 'private', useCache: false, abortSignal: signal })
  if (!found || !found.stream) return { data: { country: {}, platform: {}, since: null }, etag: null }
  const data = JSON.parse(await new Response(found.stream).text())
  return { data: { country: data.country || {}, platform: data.platform || {}, since: data.since || null }, etag: found.blob.etag }
}

// Adds one download. The write only succeeds if nobody else wrote since the read,
// so two downloads at the same moment are both counted.
async function add(country, platform, signal) {
  for (let attempt = 1; ; attempt += 1) {
    const { data, etag } = await read(signal)
    data.country[country] = (data.country[country] || 0) + 1
    data.platform[platform] = (data.platform[platform] || 0) + 1
    data.since = data.since || new Date().toISOString().slice(0, 10)
    try {
      await client.put(PATH, JSON.stringify(data), {
        access: 'private',
        contentType: 'application/json',
        addRandomSuffix: false,
        abortSignal: signal,
        ...(etag ? { ifMatch: etag } : {}),
      })
      return
    } catch (e) {
      if (attempt >= ATTEMPTS || signal?.aborted) throw e
    }
  }
}

module.exports = { PATH, configured, client, read, add }
