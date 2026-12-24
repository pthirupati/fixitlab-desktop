'use strict'
const { app, BrowserWindow, Menu, dialog, shell, session, systemPreferences } = require('electron')
const path = require('node:path')
const { Backend, updateEnv } = require('./backend')
const { isSafeExternalUrl, isSupportMailto, isAppOrigin, windowOpenTarget, isPermissionAllowed } = require('./security')
const { menuTemplate, navigateScript } = require('./menu')
const { ensureMediaAccess } = require('./media')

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

// Only once the app itself is showing: the splash screen has no routes.
function goTo(route) {
  if (!win || !backend?.port || !isAppOrigin(win.webContents.getURL(), backend.port)) return
  win.webContents.executeJavaScript(navigateScript(route))
}

function buildMenu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate(menuTemplate({ isMac: process.platform === 'darwin', go: goTo })))
}

// The engine only answers requests carrying this; no other program or web page knows it.
const launchToken = require('node:crypto').randomBytes(32).toString('hex')

// Every window, including ones the app opens itself, gets the same rules.
function guardContents(contents, port) {
  // App pages open in another app window; web links go to the browser, support mail to the mail app.
  contents.setWindowOpenHandler(({ url }) => {
    const target = windowOpenTarget(url, port, contents.getURL())
    if (target === 'window') {
      return { action: 'allow', overrideBrowserWindowOptions: {
        width: 1200, height: 800, backgroundColor: '#080a16',
        webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true },
      } }
    }
    if (target === 'external') shell.openExternal(url)
    if (target === 'navigate') {
      const { pathname, search, hash } = new URL(url)
      contents.executeJavaScript(navigateScript(pathname + search + hash)).catch(() => {})
    }
    return { action: 'deny' }
  })
  contents.on('did-create-window', (child) => guardContents(child.webContents, port))
  const keepInApp = (e, url) => {
    if (!isAppOrigin(url, port)) {
      e.preventDefault()
      if (isSafeExternalUrl(url) || isSupportMailto(url)) shell.openExternal(url)
    }
  }
  contents.on('will-navigate', keepInApp)
  contents.on('will-redirect', (e, url, _inPlace, isMainFrame) => { if (isMainFrame) keepInApp(e, url) })
  contents.on('will-attach-webview', (e) => e.preventDefault())
  // Without this, Electron silently ignores Close when a page has a beforeunload handler.
  contents.on('will-prevent-unload', (e) => {
    const leave = dialog.showMessageBoxSync(BrowserWindow.fromWebContents(contents) || win, {
      type: 'question', buttons: ['Leave', 'Stay'], defaultId: 1, cancelId: 1,
      message: 'Leave this page?', detail: 'Changes you have not saved may be lost.',
    }) === 0
    if (leave) e.preventDefault() // preventing the event is what lets the page unload
  })
}

function lockDownWindow(w, port) {
  session.defaultSession.webRequest.onBeforeSendHeaders(
    { urls: [`http://127.0.0.1:${port}/*`, `ws://127.0.0.1:${port}/*`] },
    (details, cb) => cb({ requestHeaders: { ...details.requestHeaders, 'X-FixItLab-Token': launchToken } }))

  guardContents(w.webContents, port)
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb, details) => {
    if (!isPermissionAllowed(permission, details.requestingUrl || wc.getURL(), port)) return cb(false)
    if (permission !== 'media') return cb(true)
    ensureMediaAccess(details.mediaTypes, { platform: process.platform, systemPreferences, dialog, shell, win: BrowserWindow.fromWebContents(wc) || win })
      .then(cb, () => cb(false))
  })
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
  if (!app.isPackaged && process.platform === 'darwin') app.dock.setIcon(path.join(__dirname, '..', 'assets', 'icon.png'))
  buildMenu()
  await createWindow()
  backend = new Backend({
    isPackaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    repoRoot,
    env: { FIXITLAB_DATA_DIR: process.env.FIXITLAB_DATA_DIR || path.join(app.getPath('userData'), 'data'),
           FIXITLAB_APP_VERSION: app.getVersion(),
           // Lets JavaScript labs run on machines without Node installed.
           FIXITLAB_NODE: process.execPath,
           FIXITLAB_LAUNCH_TOKEN: launchToken,
           ...updateEnv({ isPackaged: app.isPackaged, execPath: process.execPath, pid: process.pid, args: process.argv.slice(1) }) },
  })
  let started = false
  backend.onQuitForUpdate = () => shutdown(0) // the update helper swaps the files and starts the app again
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
