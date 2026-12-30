'use strict'
// Starts/stops the local FixItLab engine and tells the shell which port it is on.
const { spawn, execFile } = require('node:child_process')
const path = require('node:path')
const fs = require('node:fs')
const http = require('node:http')

const READY_RE = /FIXITLAB_READY port=(\d+)/
// Printed by the engine once a verified update is staged and waiting for the app to close.
const QUIT_FOR_UPDATE_RE = /^FIXITLAB_QUIT_FOR_UPDATE\r?$/m

// Printed by the engine when it cannot open the database: {reason, message, copies}.
const RECOVERY_RE = /^FIXITLAB_RECOVERY (\{.*\})\r?$/m

/** What the engine needs to replace and restart an installed app. Nothing when run from source. */
function updateEnv({ isPackaged, execPath, pid, args, env = process.env }) {
  if (!isPackaged) return {}
  return {
    FIXITLAB_APP_EXEC: execPath,
    FIXITLAB_APP_PID: String(pid),
    FIXITLAB_APP_ARGS: JSON.stringify(args),
    // Set only if the person chose another data folder, so the restarted app keeps using it.
    FIXITLAB_APP_DATA_OVERRIDE: env.FIXITLAB_DATA_DIR || '',
  }
}

/** Where the engine lives: bundled next to the app when packaged, else a dev override / the repo venv. */
function resolveCommand({ isPackaged, resourcesPath, repoRoot, env = process.env }) {
  // A developer override only: an installed app runs its own engine and nothing else.
  if (!isPackaged && env.FIXITLAB_BACKEND_CMD) {
    const [cmd, ...args] = env.FIXITLAB_BACKEND_CMD.split(' ').filter(Boolean)
    return { cmd, args, cwd: env.FIXITLAB_BACKEND_CWD || repoRoot }
  }
  if (isPackaged) {
    const exe = path.join(resourcesPath, 'backend', process.platform === 'win32' ? 'fixitlab-backend.exe' : 'fixitlab-backend')
    return { cmd: exe, args: [], cwd: path.dirname(exe) }
  }
  const py = process.platform === 'win32'
    ? path.join(repoRoot, 'backend', '.venv', 'Scripts', 'python.exe')
    : path.join(repoRoot, 'backend', '.venv', 'bin', 'python')
  return { cmd: py, args: ['-m', 'desktop.run_server'], cwd: path.join(repoRoot, 'backend') }
}

function postJson(port, urlPath, timeoutMs, headers = {}) {
  return new Promise((resolve) => {
    const req = http.request({ host: '127.0.0.1', port, path: urlPath, method: 'POST', timeout: timeoutMs,
      headers: { ...headers, 'Content-Length': 0 } }, (res) => { res.resume(); res.on('end', () => resolve(res.statusCode === 200)) })
    req.on('timeout', () => req.destroy())
    req.on('error', () => resolve(false))
    req.on('close', () => resolve(false))
    req.end()
  })
}

function getJson(port, urlPath, timeoutMs = 1500, headers = {}) {
  return new Promise((resolve, reject) => {
    const req = http.get({ host: '127.0.0.1', port, path: urlPath, timeout: timeoutMs, headers }, (res) => {
      let body = ''
      res.on('data', (c) => { body += c })
      res.on('end', () => {
        if (res.statusCode !== 200) return reject(new Error(`HTTP ${res.statusCode}`))
        try { resolve(JSON.parse(body)) } catch (e) { reject(e) }
      })
    })
    req.on('timeout', () => req.destroy(new Error('timeout')))
    req.on('error', reject)
  })
}

class Backend {
  constructor(opts) {
    this.opts = opts
    this.child = null
    this.port = null
    this.exited = null // { code, signal } once the process is gone
    this.logTail = []
    this.recovery = null
    this._recent = ''
  }

  /** Resolves with the port once the HTTP API answers. Rejects if the process dies or times out. */
  start({ timeoutMs = 120000 } = {}) {
    const { cmd, args, cwd } = resolveCommand(this.opts)
    const overridden = !this.opts.isPackaged && (this.opts.env?.FIXITLAB_BACKEND_CMD || process.env.FIXITLAB_BACKEND_CMD)
    if (!overridden && !fs.existsSync(cmd)) {
      return Promise.reject(new Error(`Engine not found: ${cmd}`))
    }
    const env = { ...process.env, ...(this.opts.env || {}), PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1' }
    this.child = spawn(cmd, args, { cwd, env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true })

    return new Promise((resolve, reject) => {
      let settled = false
      const done = (fn, v) => { if (!settled) { settled = true; clearTimeout(timer); fn(v) } }
      const timer = setTimeout(() => done(reject, new Error('The engine did not start in time')), timeoutMs)

      let partial = ''
      const onData = (chunk) => {
        const text = chunk.toString()
        this.logTail.push(...text.split('\n').filter(Boolean))
        if (this.logTail.length > 80) this.logTail.splice(0, this.logTail.length - 80)
        // Output arrives in arbitrary pieces: look for the line only once it is complete.
        const lines = partial + text
        partial = lines.slice(lines.lastIndexOf('\n') + 1)
        if (QUIT_FOR_UPDATE_RE.test(lines.slice(0, lines.length - partial.length))) this.onQuitForUpdate?.()
        this._recent = (this._recent + text).slice(-20000) // the line may arrive in pieces
        const broken = RECOVERY_RE.exec(this._recent)
        if (broken && !this.recovery) {
          try { this.recovery = JSON.parse(broken[1]) } catch { /* split across two chunks: the next one completes it */ }
        }
        const m = READY_RE.exec(text)
        if (m && !this.port) {
          this.port = Number(m[1])
          this._waitHealthy(this.port, timeoutMs).then(() => done(resolve, this.port), (e) => done(reject, e))
        }
      }
      this.child.stdout.on('data', onData)
      this.child.stderr.on('data', onData)
      this.child.on('error', (e) => done(reject, e))
      this.child.on('exit', (code, signal) => {
        this.exited = { code, signal }
        done(reject, new Error(`The engine stopped unexpectedly (code ${code ?? signal})`))
        this.onExit?.(this.exited)
      })
    })
  }

  async _waitHealthy(port, timeoutMs) {
    const until = Date.now() + timeoutMs
    while (Date.now() < until) {
      if (this.exited) throw new Error('The engine stopped during startup')
      const token = this.opts.env?.FIXITLAB_LAUNCH_TOKEN
      try { await getJson(port, '/api/desktop/status/', 1500, token ? { 'X-FixItLab-Token': token } : {}); return } catch { await new Promise((r) => setTimeout(r, 300)) }
    }
    throw new Error('The engine never became healthy')
  }

  /** Ask the engine to stop lab containers and helpers before it is stopped itself. */
  cleanup(timeoutMs = 20000) {
    if (!this.port || this.exited) return Promise.resolve(false)
    const token = this.opts.env?.FIXITLAB_LAUNCH_TOKEN
    return postJson(this.port, '/api/desktop/shutdown/', timeoutMs, token ? { 'X-FixItLab-Token': token } : {})
  }

  /**
   * Graceful stop (SIGTERM lets the engine stop the Ollama it started), then force after a grace period.
   * keepChildren: an update is running; on Windows the installer must survive the engine.
   */
  stop(graceMs = 6000, { keepChildren = false } = {}) {
    const child = this.child
    if (!child || this.exited) return Promise.resolve()
    const tree = keepChildren ? [] : ['/T']
    return new Promise((resolve) => {
      const force = setTimeout(() => {
        if (process.platform === 'win32') execFile('taskkill', ['/pid', String(child.pid), ...tree, '/F'], () => {})
        else { try { child.kill('SIGKILL') } catch { /* already gone */ } }
      }, graceMs)
      child.once('exit', () => { clearTimeout(force); resolve() })
      if (process.platform === 'win32') execFile('taskkill', ['/pid', String(child.pid), ...tree], () => {})
      else { try { child.kill('SIGTERM') } catch { resolve() } }
    })
  }
}

module.exports = { Backend, resolveCommand, getJson, updateEnv, READY_RE, QUIT_FOR_UPDATE_RE, RECOVERY_RE }
