'use strict'
const { app, BrowserWindow, Menu, dialog, shell, session } = require('electron')
const path = require('node:path')
const { Backend } = require('./backend')
const { isSafeExternalUrl, isAppOrigin, isPermissionAllowed } = require('./security')

const SMOKE = process.env.FIXITLAB_SMOKE_TEST === '1'
const gotLock = app.requestSingleInstanceLock()
const repoRoot = path.resolve(__dirname, '..', '..')
let backend = null
let win = null
let quitting = false

if (!gotLock) {
  app.quit() // a second launch just focuses the first window
} else {
  app.on('second-instance', () => { if (win) { if (win.isMinimized()) win.restore(); win.focus() } })
}

function splashHtml(message) {
  return 'data:text/html;charset=utf-8,' + encodeURIComponent(`<!doctype html><meta charset="utf-8">
<body style="margin:0;background:#080a16;color:#e8ecf5;font:15px system-ui;display:flex;height:100vh;align-items:center;justify-content:center;flex-direction:column;gap:14px">
<div style="width:34px;height:34px;border:3px solid #2b3560;border-top-color:#7b83ff;border-radius:50%;animation:s 1s linear infinite"></div>
<div>${message}</div><style>@keyframes s{to{transform:rotate(360deg)}}</style></body>`)
}

function buildMenu() {
  const isMac = process.platform === 'darwin'
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(isMac ? [{ role: 'appMenu' }] : []),
    { role: 'editMenu' },
    { label: 'View', submenu: [{ role: 'reload' }, { role: 'togglefullscreen' }, { type: 'separator' },
      { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }] },
    { role: 'windowMenu' },
  ]))
}

function lockDownWindow(w, port) {
  // Anything the page tries to open in a new window goes to the user's browser, https only.
  w.webContents.setWindowOpenHandler(({ url }) => {
    if (isSafeExternalUrl(url)) shell.openExternal(url)
    return { action: 'deny' }
  })
  w.webContents.on('will-navigate', (e, url) => {
    if (url.startsWith('data:')) return
    if (!isAppOrigin(url, port)) {
      e.preventDefault()
      if (isSafeExternalUrl(url)) shell.openExternal(url)
    }
  })
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb, details) =>
    cb(isPermissionAllowed(permission, details.requestingUrl || wc.getURL(), port)))
  session.defaultSession.setPermissionCheckHandler((wc, permission, origin) => isPermissionAllowed(permission, origin, port))
}

async function createWindow() {
  win = new BrowserWindow({
    width: 1360, height: 860, minWidth: 980, minHeight: 640,
    show: !SMOKE, backgroundColor: '#080a16', title: 'FixItLab',
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true, spellcheck: false },
  })
  win.on('closed', () => { win = null })
  await win.loadURL(splashHtml('Starting FixItLab…'))
}

async function start() {
  buildMenu()
  await createWindow()
  backend = new Backend({
    isPackaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    repoRoot,
    env: { FIXITLAB_DATA_DIR: process.env.FIXITLAB_DATA_DIR || path.join(app.getPath('userData'), 'data'),
           FIXITLAB_APP_VERSION: app.getVersion() },
  })
  let started = false
  backend.onExit = async (info) => {
    if (quitting || !win || !started) return
    const { response } = await dialog.showMessageBox(win, {
      type: 'error', buttons: ['Restart', 'Quit'], defaultId: 0, cancelId: 1,
      message: 'FixItLab stopped unexpectedly.',
      detail: `${(backend.logTail || []).slice(-6).join('\n')}\n\nThe full log is in the data folder under logs/fixitlab.log.`,
    })
    if (response === 0) { app.relaunch(); app.exit(0) } else app.quit()
  }
  try {
    const port = await backend.start()
    started = true
    lockDownWindow(win, port)
    await win.loadURL(`http://127.0.0.1:${port}/`)
    if (SMOKE) await smoke(port)
  } catch (err) {
    if (SMOKE) { console.log('SMOKE_RESULT ' + JSON.stringify({ ok: false, error: String(err.message || err) })); return shutdown(1) }
    await dialog.showMessageBox({ type: 'error', message: 'FixItLab could not start.',
      detail: `${err.message}\n\n${(backend?.logTail || []).slice(-8).join('\n')}` })
    shutdown(1)
  }
}

async function smoke(port) {
  await new Promise((r) => setTimeout(r, 4000))
  const info = await win.webContents.executeJavaScript(
    `({title: document.title, chars: document.body.innerText.length, text: document.body.innerText.slice(0, 120), hasNodeRequire: typeof require !== 'undefined', hasProcess: typeof process !== 'undefined'})`)
  console.log('SMOKE_RESULT ' + JSON.stringify({ ok: true, port, ...info }))
  shutdown(0)
}

async function shutdown(code = 0) {
  if (quitting) return
  quitting = true
  try { await backend?.stop() } finally { app.exit(code) }
}

app.on('before-quit', (e) => { if (!quitting) { e.preventDefault(); shutdown(0) } })
app.on('window-all-closed', () => { if (process.platform !== 'darwin' || SMOKE) shutdown(0) })
app.on('activate', () => { if (!win && backend?.port) { createWindow().then(() => { lockDownWindow(win, backend.port); return win.loadURL(`http://127.0.0.1:${backend.port}/`) }) } })

if (gotLock) app.whenReady().then(start)
