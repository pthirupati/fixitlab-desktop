// Size budget for the desktop bundle. Run after `npm run build:desktop`; fails when a limit is passed.
// "startup" is what index.html loads before the first screen: the entry script, its preloads and CSS.
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { gzipSync } from 'node:zlib'
import { fileURLToPath } from 'node:url'

const DIST = fileURLToPath(new URL('../dist-desktop/', import.meta.url))
// Limits in KiB, about 10% above the sizes measured on 2026-12-25.
const LIMITS = { startupGzip: 635, largestJsGzip: 925, totalJs: 13800 }

const html = readFileSync(join(DIST, 'index.html'), 'utf8')
const startup = [...html.matchAll(/(?:src|href)="\/?(assets\/[^"]+\.(?:js|css))"/g)].map((m) => m[1])
if (!startup.length) throw new Error('No startup assets found in dist-desktop/index.html')
const gz = (file) => gzipSync(readFileSync(join(DIST, file))).length
const js = readdirSync(join(DIST, 'assets')).filter((f) => f.endsWith('.js')).map((f) => `assets/${f}`)

const sizes = {
  startupGzip: startup.reduce((n, f) => n + gz(f), 0),
  largestJsGzip: Math.max(...js.map(gz)),
  totalJs: js.reduce((n, f) => n + statSync(join(DIST, f)).size, 0),
}

let over = false
for (const [name, bytes] of Object.entries(sizes)) {
  const kib = Math.round(bytes / 1024)
  const ok = kib <= LIMITS[name]
  over ||= !ok
  console.log(`${ok ? 'ok  ' : 'OVER'} ${name}: ${kib} KiB (limit ${LIMITS[name]})`)
}
process.exit(over ? 1 : 0)
