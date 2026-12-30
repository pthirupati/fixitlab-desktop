'use strict'
// Learner code against a real engine, in Electron, with the headers the app sends.
//   FIXITLAB_E2E_PORT, FIXITLAB_LAUNCH_TOKEN, FIXITLAB_E2E_BUNDLE (entry.js built to one file)
//   electron test-e2e/isolation.e2e.js
const { app, BrowserWindow, session } = require('electron')
const fs = require('node:fs')
const { withLaunchToken } = require('../src/security')

const port = Number(process.env.FIXITLAB_E2E_PORT)
const token = process.env.FIXITLAB_LAUNCH_TOKEN
const api = `http://127.0.0.1:${port}/api/desktop/status/`

// Each case runs in the page. `ok` is what must be true of its result.
const jsProbe = `
  var seen = [];
  try { var x = new XMLHttpRequest(); x.open('GET', '${api}', false); x.send(); seen.push('api:' + x.status) }
  catch (e) { seen.push('api:blocked') }
  try { var y = new XMLHttpRequest(); y.open('GET', 'https://example.com/', false); y.send(); seen.push('web:' + y.status) }
  catch (e) { seen.push('web:blocked') }
  seen.push('window:' + typeof window, 'document:' + typeof document, 'origin:' + self.origin);
  console.log(seen.join(' '))`
const pyProbe = `
from js import XMLHttpRequest, self
seen = []
for name, url in (('api', '${api}'), ('web', 'https://example.com/')):
    try:
        x = XMLHttpRequest.new(); x.open('GET', url, False); x.send(); seen.append(name + ':' + str(x.status))
    except Exception:
        seen.append(name + ':blocked')
print(*seen, 'origin:' + self.origin)
`
const blocked = (r) => r.ok && r.stdout.includes('api:blocked') && r.stdout.includes('web:blocked') && r.stdout.includes('origin:null')
const cases = [
  ['the app page itself can use the API', `fetch('${api}').then((r) => r.status)`, (r) => r === 200],
  ['JavaScript cannot reach the API or the web', `runners.runJavaScript(${JSON.stringify(jsProbe)})`,
    (r) => blocked(r) && r.stdout.includes('document:undefined') && r.stdout.includes('window:undefined')],
  ['Python runs', "runners.runPython('print(6 * 7)')", (r) => r.ok && r.stdout.trim() === '42'],
  ['Python cannot reach the API or the web', `runners.runPython(${JSON.stringify(pyProbe)})`, blocked],
  ['Python visible tests', "runners.runPythonTests('def f():\\n    return 2', [{ name: 't', code: 'assert f() == 2' }])",
    (r) => r.ok && r.results[0].passed],
  ['JavaScript visible tests', "runners.runJavaScriptTests('function f() { return 2 }', [{ name: 't', code: 'assert(f() === 2)' }])",
    (r) => r.ok && r.results[0].passed],
  ['API client scripts', "runners.runApiClientScripts({ tests: \"pm.test('a', () => pm.expect(1).to.equal(1))\" })",
    (r) => r.ok && r.results[0].passed],
  ['an endless JavaScript loop stops', "runners.runJavaScriptTests('while (true) {}', [], { timeoutMs: 2000 })", (r) => r.timedOut],
  ['an endless Python loop stops and the page stays alive',
    "runners.runPython('while True: pass', { timeoutMs: 3000 })", (r) => r.timedOut],
  ['Python runs again after a timeout', "runners.runPython('print(1)')", (r) => r.ok && r.stdout.trim() === '1'],
]

app.whenReady().then(async () => {
  let failed = 0
  session.defaultSession.webRequest.onBeforeSendHeaders({ urls: [`http://127.0.0.1:${port}/*`] },
    (details, cb) => cb({ requestHeaders: withLaunchToken(details.requestHeaders, token) }))
  const win = new BrowserWindow({ show: false, webPreferences: { contextIsolation: true, sandbox: true, backgroundThrottling: false } })
  try {
    await win.loadURL(`http://127.0.0.1:${port}/`)
    await win.webContents.executeJavaScript(fs.readFileSync(process.env.FIXITLAB_E2E_BUNDLE, 'utf8') + ';true')
    for (const [name, script, ok] of cases) {
      const result = await win.webContents.executeJavaScript(script)
      const pass = !!ok(result)
      failed += pass ? 0 : 1
      console.log(`${pass ? 'ok' : 'FAIL'} - ${name}: ${JSON.stringify(result)}`)
    }
  } catch (err) {
    failed += 1
    console.log(`FAIL - ${err.stack || err}`)
  }
  app.exit(failed ? 1 : 0)
})
