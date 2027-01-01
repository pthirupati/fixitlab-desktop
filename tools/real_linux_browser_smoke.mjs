// The Real Linux page's worker in Chromium, with the installed component served over HTTP (CI; needs Playwright).
//   node tools/real_linux_browser_smoke.mjs <component folder>
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'

const { chromium } = createRequire(path.resolve('frontend/package.json'))('playwright')
const dir = process.argv[2]
const server = http.createServer((req, res) => {
  const name = req.url.split('/').pop()
  const file = name === 'real-linux-worker.js' ? 'frontend/public/real-linux-worker.js' : path.join(dir, name)
  res.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval'; worker-src 'self' blob:; connect-src 'self' data: blob:")
  if (!name) return res.end('<!doctype html><title>t</title>')
  res.setHeader('Content-Type', name.endsWith('.js') ? 'text/javascript' : name.endsWith('.wasm') ? 'application/wasm' : 'application/octet-stream')
  fs.createReadStream(file).on('error', () => { res.statusCode = 404; res.end() }).pipe(res)
})
await new Promise((r) => server.listen(0, '127.0.0.1', r))
const browser = await chromium.launch()
const page = await browser.newPage()
page.on('console', (m) => console.log(m.text()))
const base = `http://127.0.0.1:${server.address().port}/`
await page.goto(base)
const out = await page.evaluate((base) => new Promise((resolve) => {
  const worker = new Worker('/real-linux-worker.js')
  let text = ''
  let asked = false
  worker.onerror = (e) => resolve(`worker error: ${e.message}`)
  worker.onmessage = ({ data }) => {
    if (data.type !== 'output') return resolve(`error: ${data.type}`)
    text += String.fromCharCode(...data.bytes)
    if (!asked && text.endsWith('# ')) { asked = true; worker.postMessage({ type: 'input', text: 'echo FXL-$((6*7))\n' }) }
    if (text.includes('FXL-42')) { worker.terminate(); resolve('OK') }
  }
  setTimeout(() => resolve(`timeout: ${text.slice(-2000)}`), 240000)
  worker.postMessage({ type: 'start', base })
}), base)
console.log(out)
await browser.close()
server.close()
process.exit(out === 'OK' ? 0 : 1)
