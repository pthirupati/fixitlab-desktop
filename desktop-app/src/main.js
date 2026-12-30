'use strict'
const { app, BrowserWindow, Menu, dialog, screen, shell, session, systemPreferences } = require('electron')
const path = require('node:path')
const { Backend, updateEnv } = require('./backend')
const { isSafeExternalUrl, isSupportMailto, isAppOrigin, windowOpenTarget, isPermissionAllowed, withLaunchToken } = require('./security')
const { menuTemplate, navigateScript, actionScript } = require('./menu')
const { contextMenuTemplate } = require('./contextMenu')
const { openExternal } = require('./external')
const { recoveryDialog, confirmReset } = require('./recovery')
const { ensureMediaAccess } = require('./media')
const windowState = require('./windowState')
const { followRoute } = require('./throttle')
const { createLog } = require('./shellLog')

const SMOKE = process.env.FIXITLAB_SMOKE_TEST === '1'
const gotLock = app.requestSingleInstanceLock()
const repoRoot = path.resolve(__dirname, '..', '..')
let backend = null
let win = null
let quitting = false
let pendingRoute = null // a menu choice made before the app's page was ready
const launchedAt = Date.now()
const dataDir = () => process.env.FIXITLAB_DATA_DIR || path.join(app.getPath('userData'), 'data')
const stateFile = () => path.join(app.getPath('userData'), 'window-state.json')
const zoomFile = () => path.join(app.getPath('userData'), 'zoom.json')
let writeLog = null
const log = (level, message) => (writeLog ||= createLog(dataDir()))(level, message)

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

const appUrl = () => `http://127.0.0.1:${backend.port}/`
const showingApp = () => !!win && !!backend?.port && isAppOrigin(win.webContents.getURL(), backend.port)

// The Help menu stays usable with the window closed (macOS) and during the splash screen.
function goTo(route) {
  if (showingApp()) {
    win.webContents.executeJavaScript(navigateScript(route)).catch((e) => log('ERROR', `menu navigation: ${e.message}`))
    win.show()
    return
  }
  pendingRoute = route
  if (!win && backend?.port) openApp()
}

function act(name) {
  const target = BrowserWindow.getFocusedWindow() || win
  if (target && !target.isDestroyed()) target.webContents.executeJavaScript(actionScript(name)).catch(() => {})
}

function buildMenu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate(menuTemplate({ isMac: process.platform === 'darwin', go: goTo, act })))
}

// The engine only answers requests carrying this; no other program or web page knows it.
const launchToken = require('node:crypto').randomBytes(32).toString('hex')

const leaveApp = (url, contents) => openExternal(url, { shell, dialog, win: BrowserWindow.fromWebContents(contents) || win })
  .catch((e) => log('ERROR', `could not open a link: ${e.message}`))

// Every window, including ones the app opens itself, gets the same rules.
function guardContents(contents, port) {
  followRoute(contents)
  // App pages open in another app window; web links go to the browser, support mail to the mail app.
  contents.setWindowOpenHandler(({ url }) => {
    const target = windowOpenTarget(url, port, contents.getURL())
    if (target === 'window') {
      return { action: 'allow', overrideBrowserWindowOptions: {
        width: 1200, height: 800, backgroundColor: '#080a16',
        webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true },
      } }
    }
    if (target === 'external') leaveApp(url, contents)
    if (target === 'navigate') {
      const { pathname, search, hash } = new URL(url)
      contents.executeJavaScript(navigateScript(pathname + search + hash)).catch(() => {})
    }
    return { action: 'deny' }
  })
  // Right click: cut, copy and paste, in terminals too. A page with its own menu cancels this event before it gets here.
  contents.on('context-menu', (_e, params) => {
    const items = contextMenuTemplate(params)
    if (items.length) Menu.buildFromTemplate(items).popup({ window: BrowserWindow.fromWebContents(contents) || win })
  })
  contents.on('did-create-window', (child) => guardContents(child.webContents, port))
  const keepInApp = (e, url) => {
    if (!isAppOrigin(url, port)) {
      e.preventDefault()
      if (isSafeExternalUrl(url) || isSupportMailto(url)) leaveApp(url, contents)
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
    // Once the engine has stopped, anything answering on its port is another program: send it nothing.
    (details, cb) => cb(backend.exited ? { cancel: true } : { requestHeaders: withLaunchToken(details.requestHeaders, launchToken) }))

  guardContents(w.webContents, port)
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb, details) => {
    if (!isPermissionAllowed(permission, details.requestingUrl || wc.getURL(), port, wc.getURL())) return cb(false)
    if (permission !== 'media') return cb(true)
    ensureMediaAccess(details.mediaTypes, { platform: process.platform, systemPreferences, dialog, shell, win: BrowserWindow.fromWebContents(wc) || win })
      .then(cb, () => cb(false))
  })
  session.defaultSession.setPermissionCheckHandler((wc, permission, origin) => isPermissionAllowed(permission, origin, port, wc?.getURL()))
}

/** The minimum window size for one screen, as BrowserWindow options. */
const minBounds = (display) => {
  const { width, height } = windowState.minSize(display?.workArea)
  return { minWidth: width, minHeight: height }
}

/** Zooming the display or moving to a smaller screen must lower the minimum, or controls end up off screen. */
function followScreenSize(target) {
  const apply = () => {
    if (target.isDestroyed()) return
    const { minWidth, minHeight } = minBounds(screen.getDisplayMatching(target.getBounds()))
    target.setMinimumSize(minWidth, minHeight)
  }
  screen.on('display-metrics-changed', apply)
  target.on('move', apply)
  target.on('closed', () => screen.removeListener('display-metrics-changed', apply))
}

async function createWindow() {
  // The primary display first: it is where a window with no usable saved position opens.
  const primary = screen.getPrimaryDisplay()
  const others = screen.getAllDisplays().filter((d) => d.id !== primary.id)
  const saved = windowState.restoreBounds(windowState.load(stateFile()), [primary, ...others].map((d) => d.workArea))
  const { maximized, fullscreen, ...bounds } = saved
  win = new BrowserWindow({
    ...bounds, ...minBounds(bounds.x === undefined ? primary : screen.getDisplayMatching(bounds)),
    show: !SMOKE, backgroundColor: '#080a16', title: 'FixItLab',
    // Background throttling stays on; followRoute lifts it for interview pages only.
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true, spellcheck: false },
  })
  if (!SMOKE) {
    if (maximized) win.maximize()
    if (fullscreen) win.setFullScreen(true)
    windowState.track(stateFile(), win)
  }
  followScreenSize(win)
  win.on('closed', () => { win = null })
  // Mouse back/forward buttons (Windows and Linux) and the macOS three-finger swipe.
  win.on('app-command', (_e, command) => {
    if (command === 'browser-backward') act('back')
    if (command === 'browser-forward') act('forward')
  })
  win.on('swipe', (_e, direction) => {
    if (direction === 'left') act('back')
    if (direction === 'right') act('forward')
  })
  win.on('unresponsive', () => onUnresponsive(win))
  await win.loadURL(splashHtml('Starting FixItLab…'))
}

async function loadApp() {
  lockDownWindow(win, backend.port)
  await win.loadURL(appUrl())
  if (!SMOKE) windowState.keepZoom(zoomFile(), win.webContents)
  if (pendingRoute) {
    const route = pendingRoute
    pendingRoute = null
    goTo(route)
  }
}

let opening = null
/** A new window on the running app (dock click or menu choice after the window was closed). */
function openApp() {
  opening ||= createWindow().then(loadApp).catch((e) => log('ERROR', `could not reopen the window: ${e.message}`))
    .finally(() => { opening = null })
  return opening
}

async function onUnresponsive(target) {
  log('ERROR', 'window stopped responding')
  if (!target || target.isDestroyed()) return
  const { response } = await dialog.showMessageBox(target, {
    type: 'warning', buttons: ['Wait', 'Reload'], defaultId: 0, cancelId: 0,
    message: 'FixItLab is not responding.', detail: 'Wait for it to finish, or reload the window. Saved progress is kept.',
  })
  if (response === 1 && !target.isDestroyed()) target.webContents.forcefullyCrashRenderer()
}

function watchForCrashes() {
  app.on('render-process-gone', async (_e, contents, details) => {
    if (details.reason === 'clean-exit' || quitting) return
    log('ERROR', `window crashed (${details.reason}, exit ${details.exitCode})`)
    const owner = BrowserWindow.fromWebContents(contents)
    if (!owner || owner.isDestroyed()) return
    const { response } = await dialog.showMessageBox(owner, {
      type: 'error', buttons: ['Reload', 'Quit'], defaultId: 0, cancelId: 1,
      message: 'This window stopped working.', detail: 'Reload to carry on. Saved progress is kept.',
    })
    if (response === 1) app.quit()
    else if (!owner.isDestroyed()) contents.reload()
  })
  app.on('child-process-gone', (_e, details) => {
    if (details.reason !== 'clean-exit') log('ERROR', `${details.type} process gone (${details.reason})`)
  })
  process.on('uncaughtException', (err) => {
    log('ERROR', `uncaught exception: ${err.stack || err.message}`)
    dialog.showErrorBox('FixItLab hit a problem', `${err.message}\n\nRestart the app if something stops working.`)
  })
  process.on('unhandledRejection', (reason) => log('ERROR', `unhandled rejection: ${reason?.stack || reason}`))
}

/** Launch time and memory, so a slower or heavier release shows up in the log. */
function logStartup(engineMs) {
  const memoryMb = Math.round(app.getAppMetrics().reduce((sum, p) => sum + p.memory.workingSetSize, 0) / 1024)
  log('INFO', `startup: ready in ${Date.now() - launchedAt} ms (engine ${engineMs} ms), app processes ${memoryMb} MB, version ${app.getVersion()}`)
}

/** The engine could not open the database: let the person choose what to do. Resolves with the choice, or null. */
async function askRecovery(info) {
  const { options, choices } = recoveryDialog(info)
  for (;;) {
    const { response } = await dialog.showMessageBox(options)
    const choice = choices[response]
    if (choice === 'folder') { await shell.openPath(dataDir()); continue }
    if (choice !== 'reset') return choice
    if ((await dialog.showMessageBox(confirmReset())).response === 1) return choice
  }
}

async function start(recover = '') {
  if (!recover) {
    if (!app.isPackaged && process.platform === 'darwin') app.dock.setIcon(path.join(__dirname, '..', 'assets', 'icon.png'))
    watchForCrashes()
    buildMenu()
    await createWindow()
  }
  backend = new Backend({
    isPackaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    repoRoot,
    env: { FIXITLAB_DATA_DIR: dataDir(),
           FIXITLAB_APP_VERSION: app.getVersion(),
           // Lets JavaScript labs run on machines without Node installed.
           FIXITLAB_NODE: process.execPath,
           FIXITLAB_LAUNCH_TOKEN: launchToken,
           // The engine leaves by itself if this process dies without stopping it.
           FIXITLAB_PARENT_PID: String(process.pid),
           ...(recover ? { FIXITLAB_RECOVER: recover } : {}),
           ...updateEnv({ isPackaged: app.isPackaged, execPath: process.execPath, pid: process.pid, args: process.argv.slice(1) }) },
  })
  let started = false
  backend.onQuitForUpdate = () => shutdown(0, { forUpdate: true }) // the update helper swaps the files and starts the app again
  backend.onExit = async (info) => {
    if (quitting || !started) return
    log('ERROR', `engine stopped unexpectedly (code ${info.code ?? info.signal})`)
    const { response } = await dialog.showMessageBox({
      type: 'error', buttons: ['Restart', 'Quit'], defaultId: 0, cancelId: 1,
      message: 'FixItLab stopped unexpectedly.',
      detail: `${(backend.logTail || []).slice(-6).join('\n')}\n\nThe full log is in the data folder under logs/fixitlab.log.`,
    })
    if (response === 0) { app.relaunch(); app.exit(0) } else app.quit()
  }
  try {
    const engineStarted = Date.now()
    const port = await backend.start()
    started = true
    const engineMs = Date.now() - engineStarted
    if (!win) await createWindow() // closed during the splash screen
    await loadApp()
    logStartup(engineMs)
    if (SMOKE) await smoke(port)
  } catch (err) {
    log('ERROR', `could not start: ${err.message}`)
    if (SMOKE) { console.log('SMOKE_RESULT ' + JSON.stringify({ ok: false, error: String(err.message || err) })); return shutdown(1) }
    await new Promise((r) => setTimeout(r, 300)) // the engine's last words may still be on their way
    if (backend?.recovery) {
      const choice = await askRecovery(backend.recovery)
      if (!choice) return shutdown(1)
      await backend.stop(3000)
      return start(choice)
    }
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

async function shutdown(code = 0, { forUpdate = false } = {}) {
  if (quitting) return
  quitting = true
  try {
    await backend?.cleanup() // lab containers must not outlive the app
    await backend?.stop(6000, { keepChildren: forUpdate })
  } finally { app.exit(code) }
}

app.on('before-quit', (e) => { if (!quitting) { e.preventDefault(); shutdown(0) } })
app.on('window-all-closed', () => { if (process.platform !== 'darwin' || SMOKE) shutdown(0) })
app.on('activate', () => { if (!win && backend?.port) openApp() })
// Ctrl+C or a logout: stop labs the same way as Quit.
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => shutdown(0))

if (gotLock) app.whenReady().then(() => start())
