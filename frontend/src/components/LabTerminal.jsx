import { useEffect, useRef, useState, useCallback, memo, forwardRef, useImperativeHandle } from 'react'
import {
  Download, Maximize2, Minimize2, Minus, Plus, Columns2, X, Search, Settings, ChevronUp, ChevronDown,
} from 'lucide-react'
import { useAuthStore } from '../store/authStore'
import { refreshSession } from '../api/client'
import LazyTerminalEditor from './editor/LazyTerminalEditor'
import { EDITOR_OSC, createEditorChannel } from './editor/terminalChannel'
import {
  CURSOR_STYLES, MAX_FONT, MIN_FONT, SCROLLBACK_SIZES, loadTerminalPrefs, onTerminalPrefs, saveTerminalPrefs, xtermPrefs,
} from './terminal/terminalPrefs'
import { findMatches, showMatch } from './terminal/terminalSearch'

const WS_NO_RECONNECT = new Set([1000, 4001, 4003, 4004, 4005, 4008, 4500])

// The socket reads useAuthStore.accessToken at connect time and, unlike an axios request,
// is not retried on 401: refresh through the shared call and let the caller reconnect.
async function refreshAuthToken() {
  try {
    if (await refreshSession()) return true
    // Cookie-only session: middleware accepts httpOnly cookie even without body token.
    return useAuthStore.getState().isAuthenticated
  } catch {
    return false
  }
}

const WS_CLOSE_MESSAGES = {
  4001: '\r\n\x1b[1;31mAuthentication expired — refresh the page to reconnect.\x1b[0m\r\n',
  4003: '\r\n\x1b[1;33mLab is not running yet — wait for provisioning to finish.\x1b[0m\r\n',
  4004: '\r\n\x1b[1;31mLab session not found.\x1b[0m\r\n',
  4005: '\r\n\x1b[1;31mLab environment not ready — try again in a few seconds.\x1b[0m\r\n',
  4008: '\r\n\x1b[1;31mToo many terminal tabs open — close another tab and refresh.\x1b[0m\r\n',
  4500: '\r\n\x1b[1;31mCould not connect to lab shell.\x1b[0m\r\n',
}

const TERMINAL_PROFILES = {
  powershell: {
    label: 'Windows PowerShell',
    icon: 'PS',
    prompt: 'PS C:\\Users\\Administrator>',
    theme: { background: '#012456', foreground: '#f3f6fb', cursor: '#ffffff', selectionBackground: '#1b5f9e' },
  },
  cmd: {
    label: 'Windows CMD',
    icon: 'C:\\',
    prompt: 'C:\\Users\\Administrator>',
    theme: { background: '#000000', foreground: '#c0c0c0', cursor: '#ffffff', selectionBackground: '#333333' },
  },
  linux: {
    label: 'Linux Bash',
    icon: '$',
    prompt: 'root@ubuntu:~$',
    theme: { background: '#020617', foreground: '#e2e8f0', cursor: '#06b6d4', selectionBackground: '#334155' },
  },
  esxi: {
    label: 'ESXi Shell',
    icon: 'ESX',
    prompt: '[root@esxi:~]',
    theme: { background: '#2b2f36', foreground: '#e8edf2', cursor: '#f59e0b', selectionBackground: '#4b5563' },
  },
  ansible: {
    label: 'Ansible/AWX CLI',
    icon: 'A',
    prompt: 'awx@controller:~$',
    theme: { background: '#0b1020', foreground: '#dbeafe', cursor: '#60a5fa', selectionBackground: '#1e3a8a' },
  },
  terraform: {
    label: 'Terraform CLI',
    icon: 'TF',
    prompt: 'terraform@workspace:~/infra$',
    theme: { background: '#120b2d', foreground: '#ede9fe', cursor: '#a78bfa', selectionBackground: '#4c1d95' },
  },
  kubectl: {
    label: 'Kubernetes/kubectl',
    icon: 'K8s',
    prompt: 'admin@cluster:~$',
    theme: { background: '#061225', foreground: '#dbeafe', cursor: '#38bdf8', selectionBackground: '#1d4ed8' },
  },
}

function inferProfiles(session, hostKey, label) {
  const sim = String(session?.simulation_type || '').toLowerCase()
  const tech = String(session?.technology_slug || session?.technology_name || '').toLowerCase()
  const text = `${sim} ${tech} ${hostKey || ''} ${label || ''}`.toLowerCase()
  if (text.includes('windows')) return ['powershell', 'cmd']
  if (text.includes('vmware') || text.includes('vsphere') || text.includes('esxi')) return ['esxi', 'linux']
  if (text.includes('terraform')) return ['terraform', 'linux']
  if (text.includes('awx') || text.includes('ansible')) return ['ansible', 'linux']
  if (text.includes('kubernetes') || text.includes('k8s') || text.includes('kubectl')) return ['kubectl', 'linux']
  return ['linux']
}

/**
 * Shared readiness/retry helper for terminal command sends.
 *
 * A LabTerminal only accepts commands once its xterm is mounted and the
 * WebSocket handshake has completed (or the sim/cloud onReady fallback fires).
 * Callers used to fire-and-forget a `sendCommand`, which returned false while
 * the socket was still connecting and produced a spurious "Terminal not ready"
 * toast. This helper instead polls `getTerminal().isConnected()` on a bounded
 * loop and flushes the command the moment the shell is ready; it only reports
 * an error after the timeout expires.
 *
 * It is intentionally free of React/DOM so it can be unit-tested with an
 * injected timer. `getTerminal` is called on every tick (the terminal ref may
 * not exist yet — e.g. a host switch or a lazily-mounted IDE panel).
 *
 * @returns {() => boolean} a cancel function; returns true if it stopped a
 *   still-pending send, false if the send had already resolved.
 */
export function scheduleReadySend(cmd, {
  getTerminal,
  onSuccess,
  onError,
  timeoutMs = 6000,
  intervalMs = 200,
  initialDelayMs = 0,
  now = () => Date.now(),
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (id) => clearTimeout(id),
} = {}) {
  let done = false
  let handle = null
  const deadline = now() + timeoutMs
  const finish = (fn, arg) => {
    if (done) return
    done = true
    handle = null
    fn?.(arg)
  }
  const attempt = () => {
    if (done) return
    const term = typeof getTerminal === 'function' ? getTerminal() : null
    if (term?.isConnected?.() && term.sendCommand(cmd)) {
      finish(onSuccess, cmd)
      return
    }
    if (now() >= deadline) {
      finish(onError, cmd)
      return
    }
    handle = setTimer(attempt, intervalMs)
  }
  handle = setTimer(attempt, initialDelayMs)
  return () => {
    if (done) return false
    done = true
    if (handle != null) clearTimer(handle)
    handle = null
    return true
  }
}

/**
 * Single xterm + WebSocket pane: one shell session on a lab host (primary, companion, or ssh_client).
 */
const TerminalPane = forwardRef(function TerminalPane({
  sessionId,
  session,
  hostKey = 'primary',
  tab = 1,
  theme,
  fontSize,
  prefs,
  onFind,
  blockedCommands = [],
  welcomeHint = '',
  layoutKey,
  onReady,
  onStatus,
  visible = true,
}, ref) {
  const paneRef = useRef(null)
  const mountElRef = useRef(null)
  const [mountReady, setMountReady] = useState(false)
  const mountRef = useCallback((node) => {
    mountElRef.current = node
    setMountReady(Boolean(node))
  }, [])
  const blockedCommandsRef = useRef(blockedCommands)
  const welcomeHintRef = useRef(welcomeHint)
  // `onReady` joins the same always-fresh-prop idiom. Every caller passes an
  // inline arrow (LabRunner.jsx:3522/3544/3573, TerraformWorkspaceIde.jsx:336,
  // PackerWorkspaceIde.jsx:453), so its identity changes on every parent
  // render. Adding it to the init effect's dep array would tear down and
  // remount xterm + the WebSocket on each of those renders, dropping the user's
  // shell mid-session; keeping it out of the array without a ref pinned the
  // FIRST arrow for the effect's lifetime, so a `terminalHost` change that did
  // not otherwise retrigger init fired readiness for the previous host and the
  // queued command flushed into the wrong pane.
  const onReadyRef = useRef(onReady)
  blockedCommandsRef.current = blockedCommands
  welcomeHintRef.current = welcomeHint
  onReadyRef.current = onReady
  const xtermRef = useRef(null)
  const wsRef = useRef(null)
  const fitAddonRef = useRef(null)
  const reconnectAttempts = useRef(0)
  const reconnectTimerRef = useRef(null)
  const inputBufferRef = useRef('')
  const initGenRef = useRef(0)
  const maxReconnectAttempts = 10
  const fontSizeRef = useRef(fontSize)
  fontSizeRef.current = fontSize
  const themeRef = useRef(theme)
  themeRef.current = theme
  const onStatusRef = useRef(onStatus)
  onStatusRef.current = onStatus
  const prefsRef = useRef(prefs)
  prefsRef.current = prefs
  const onFindRef = useRef(onFind)
  onFindRef.current = onFind
  const searchRef = useRef({ query: '', index: -1 })
  const setStatusText = (text) => onStatusRef.current?.(text)
  // vi/nano: the server opens the editor over this pane; see editor/terminalChannel.js.
  const [editorFile, setEditorFile] = useState(null)
  const channelRef = useRef(null)
  if (!channelRef.current) {
    channelRef.current = createEditorChannel({
      onOpen: setEditorFile,
      send: (frame) => {
        const ws = wsRef.current
        if (!ws || ws.readyState !== WebSocket.OPEN) return false
        ws.send(JSON.stringify(frame))
        return true
      },
    })
  }
  const closeEditor = useCallback(() => {
    channelRef.current.close()
    setEditorFile(null)
    requestAnimationFrame(() => xtermRef.current?.focus?.())
  }, [])

  useImperativeHandle(ref, () => ({
    // step -1 is the match above, 1 the one below; a new query starts at the newest.
    find(query, step = -1) {
      const term = xtermRef.current
      const matches = findMatches(term, query)
      const last = searchRef.current
      let index = -1
      if (matches.length) {
        index = last.query !== query || last.index < 0 ? matches.length - 1 : (last.index + step + matches.length) % matches.length
        showMatch(term, matches[index])
      } else {
        term?.clearSelection?.()
      }
      searchRef.current = { query, index }
      return { index, count: matches.length }
    },
    focus() {
      xtermRef.current?.focus?.()
    },
    sendCommand(text) {
      const ws = wsRef.current
      if (!ws || ws.readyState !== WebSocket.OPEN || !text) return false
      for (const ch of text) {
        ws.send(JSON.stringify({ input: ch }))
      }
      ws.send(JSON.stringify({ input: '\r' }))
      return true
    },
    isConnected() {
      return wsRef.current?.readyState === WebSocket.OPEN
    },
    downloadLog() {
      const buffer = xtermRef.current?.buffer?.active
      if (!buffer) return
      const lines = []
      for (let i = 0; i < buffer.length; i += 1) {
        lines.push(buffer.getLine(i)?.translateToString(true) || '')
      }
      const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `fixitlab-terminal-${hostKey || 'primary'}-${tab}-${Date.now()}.log`
      a.click()
      URL.revokeObjectURL(url)
    },
  }), [hostKey, tab])

  useEffect(() => {
    const mountNode = mountElRef.current
    if (!session || session.status !== 'RUNNING' || !mountReady || !mountNode) return
    const isSimulation = session.provider === 'simulation'
    const hasResource = session.container_id || session.instance_id || isSimulation
    if (!hasResource) return

    const gen = ++initGenRef.current
    let disposed = false
    let cleanup = () => {}

    const init = async () => {
      const { Terminal } = await import('@xterm/xterm')
      const { FitAddon } = await import('@xterm/addon-fit')
      const { WebLinksAddon } = await import('@xterm/addon-web-links')
      await import('@xterm/xterm/css/xterm.css')
      if (disposed || gen !== initGenRef.current || !mountElRef.current) return

      reconnectAttempts.current = 0

      const term = new Terminal({
        ...xtermPrefs(prefsRef.current, { fontSize: fontSizeRef.current, cursorStyle: 'bar' }),
        fontSize: fontSizeRef.current,
        lineHeight: 1.2,
        fontFamily: '"JetBrains Mono", "Fira Code", monospace',
        theme: themeRef.current,
        allowProposedApi: false,
      })
      const fitAddon = new FitAddon()
      term.loadAddon(fitAddon)
      term.loadAddon(new WebLinksAddon())
      term.open(mountNode)
      // Ctrl+Shift+F or Cmd+F opens find; plain Ctrl+F stays with the shell.
      term.attachCustomKeyEventHandler?.((e) => {
        const find = e.type === 'keydown' && e.key.toLowerCase() === 'f' && !e.altKey && (e.metaKey || (e.ctrlKey && e.shiftKey))
        if (find) {
          e.preventDefault()
          onFindRef.current?.()
        }
        return !find
      })
      term.parser?.registerOscHandler?.(EDITOR_OSC, (data) => channelRef.current.receive(data))
      fitAddon.fit()
      xtermRef.current = term
      fitAddonRef.current = fitAddon

      const hint = welcomeHintRef.current
      if (hint) {
        term.write(`\r\n\x1b[1;36m${hint}\x1b[0m\r\n`)
      }

      const isCloud = session?.provider === 'aws_ec2' || session?.provider === 'digitalocean'
      const shellReadyRef = { current: false }
      const readyFiredRef = { current: false }
      const reconnectMsgShown = { current: false }
      const authRefreshTriedRef = { current: false }
      const connectingRef = { current: false }
      const connectionStableAtRef = { current: null }
      const pauseUntilVisibleRef = { current: false }
      const resizeDebounceRef = { current: null }

      const fireReady = () => {
        if (!readyFiredRef.current) {
          readyFiredRef.current = true
          onReadyRef.current?.()
        }
      }

      const markStable = () => {
        connectionStableAtRef.current = Date.now()
      }

      const sendResize = () => {
        // The simulated shell needs the size too: top, watch and less lay their screens out to it.
        if (!(isCloud || isSimulation) || !shellReadyRef.current) return
        if (wsRef.current?.readyState === WebSocket.OPEN && term.cols && term.rows) {
          wsRef.current.send(JSON.stringify({ resize: { cols: term.cols, rows: term.rows } }))
        }
      }

      const scheduleResize = () => {
        if (resizeDebounceRef.current) clearTimeout(resizeDebounceRef.current)
        resizeDebounceRef.current = setTimeout(sendResize, 300)
      }

      const blockedPatterns = (blockedCommandsRef.current || []).map(entry => {
        if (!entry || typeof entry !== 'string') return null
        const raw = entry.trim()
        if (!raw) return null
        try {
          if (raw.startsWith('^')) return { pattern: new RegExp(raw, 'i'), label: raw }
          const escaped = raw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
          return { pattern: new RegExp(`(?:^|[;&|]\\s*)${escaped}`, 'i'), label: raw }
        } catch { return null }
      }).filter(Boolean)

      const buildWsUrl = () => {
        const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
        const params = new URLSearchParams()
        if (hostKey && hostKey !== 'primary') params.set('host', hostKey)
        if (tab > 1) params.set('tab', String(tab))
        const qs = params.toString()
        return `${protocol}://${window.location.host}/ws/terminal/${sessionId}/${qs ? `?${qs}` : ''}`
      }

      const ensureWsAuth = async () => {
        const { accessToken, isAuthenticated } = useAuthStore.getState()
        if (accessToken && accessToken !== 'null') return true
        if (isAuthenticated) {
          const refreshed = await refreshAuthToken()
          if (refreshed) return true
          // Cookie-only sessions: same-origin WebSocket sends httpOnly access_token automatically.
          return true
        }
        return false
      }

      const bindEnterRetry = (message) => {
        term.write(message)
        const retryHandler = term.onData((data) => {
          if (data === '\r' || data === '\n') {
            retryHandler.dispose()
            reconnectAttempts.current = 0
            term.write('\r\n\x1b[1;36mRetrying connection...\x1b[0m\r\n')
            connectWs()
          }
        })
      }

      const scheduleReconnect = (delayMs, message) => {
        if (disposed) return
        if (document.hidden) {
          pauseUntilVisibleRef.current = true
          return
        }
        if (message && !reconnectMsgShown.current) {
          reconnectMsgShown.current = true
          term.write(message)
        }
        reconnectTimerRef.current = setTimeout(connectWs, delayMs)
      }

      const connectWs = async () => {
        if (disposed || connectingRef.current) return
        if (document.hidden) {
          pauseUntilVisibleRef.current = true
          return
        }
        pauseUntilVisibleRef.current = false
        connectingRef.current = true
        if (!(await ensureWsAuth())) {
          connectingRef.current = false
          if (!disposed) {
            term.write('\r\n\x1b[1;33mSign in required — refresh the page or log in again.\x1b[0m\r\n')
            bindEnterRetry('\x1b[1;33mPress Enter to retry connection...\x1b[0m\r\n')
          }
          return
        }
        if (reconnectTimerRef.current) {
          clearTimeout(reconnectTimerRef.current)
          reconnectTimerRef.current = null
        }
        const prev = wsRef.current
        if (prev) {
          prev.onclose = null
          prev.onmessage = null
          if (prev._readyFallback) clearTimeout(prev._readyFallback)
          if (prev._stableTimer) clearTimeout(prev._stableTimer)
          if (prev._clientPing) clearInterval(prev._clientPing)
          if (prev.readyState === WebSocket.OPEN || prev.readyState === WebSocket.CONNECTING) {
            prev.close(1000)
          }
        }
        const ws = new WebSocket(buildWsUrl())
        wsRef.current = ws
        ws.onopen = () => {
          setStatusText('Connected')
          connectingRef.current = false
          shellReadyRef.current = false
          // Only clear the retry budget once the socket survives a stable
          // window. Resetting on bare onopen made an open->die-within-8s socket
          // loop forever at "Reconnecting (1/10)" (the count reset every cycle).
          // Gating the reset behind a stability timer keeps a flapping
          // connection bounded so it surfaces the manual "press Enter" retry
          // instead of an endless silent loop, while a genuinely-recovered
          // connection still earns a fresh budget for future drops.
          if (ws._stableTimer) clearTimeout(ws._stableTimer)
          ws._stableTimer = setTimeout(() => {
            reconnectAttempts.current = 0
            reconnectMsgShown.current = false
          }, 10000)
          const fallbackMs = isSimulation ? 800 : isCloud ? 8000 : 1500
          ws._readyFallback = setTimeout(fireReady, fallbackMs)
          // Client-side keepalive. The backend pings server->client every 25s,
          // but an idle terminal sends nothing client->server, and some proxies
          // / NAT gateways reap a tunnel based on CLIENT inactivity only. Send a
          // tiny no-op every 20s (the consumer ignores any frame without an
          // "input"/"resize" key) so the connection stays warm in both
          // directions and idle terminals stop dropping into the reconnect loop.
          if (ws._clientPing) clearInterval(ws._clientPing)
          ws._clientPing = setInterval(() => {
            if (ws.readyState === WebSocket.OPEN) {
              try { ws.send(JSON.stringify({ keepalive: 1 })) } catch { /* socket closing */ }
            }
          }, 20000)
        }
        ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data)
            if (data.type === 'ping') return
            if (data.type === 'shell_respawn') {
              reconnectAttempts.current = 0
              shellReadyRef.current = false
              if (data.output) term.write(data.output)
              return
            }
            if (data.type === 'shell_ready') {
              shellReadyRef.current = true
              markStable()
              if (ws._readyFallback) clearTimeout(ws._readyFallback)
              scheduleResize()
              fireReady()
              return
            }
            if (data.output) {
              markStable()
              term.write(data.output)
            }
          } catch { term.write(event.data) }
        }
        ws.onclose = (e) => {
          setStatusText(e.code === 1000 ? 'Closed' : 'Reconnecting')
          connectingRef.current = false
          if (ws._readyFallback) clearTimeout(ws._readyFallback)
          if (ws._stableTimer) clearTimeout(ws._stableTimer)
          if (ws._clientPing) clearInterval(ws._clientPing)
          if (disposed || e.code === 1000) return
          // Auth expired: silently refresh the access token once and reconnect
          // instead of dead-ending on "refresh the page".
          if (e.code === 4001 && !authRefreshTriedRef.current) {
            authRefreshTriedRef.current = true
            term.write('\r\n\x1b[1;33mSession expired — refreshing credentials...\x1b[0m\r\n')
            refreshAuthToken().then((ok) => {
              if (disposed) return
              if (ok) {
                reconnectAttempts.current = 0
                reconnectMsgShown.current = false
                connectWs()
              } else {
                term.write(WS_CLOSE_MESSAGES[4001])
                bindEnterRetry('\x1b[1;33mPress Enter to retry connection...\x1b[0m\r\n')
              }
            })
            return
          }
          if (WS_NO_RECONNECT.has(e.code)) {
            term.write(WS_CLOSE_MESSAGES[e.code] || '\r\n\x1b[1;31mConnection closed.\x1b[0m\r\n')
            if (e.code === 4500) {
              bindEnterRetry('\x1b[1;33mPress Enter to retry connection...\x1b[0m\r\n')
            }
            return
          }
          const wasStable = connectionStableAtRef.current
            && (Date.now() - connectionStableAtRef.current) > 8000
          if (reconnectAttempts.current >= maxReconnectAttempts) {
            bindEnterRetry('\r\n\x1b[1;31mConnection lost after multiple attempts.\x1b[0m Press Enter to retry.\x1b[0m\r\n')
            return
          }
          reconnectAttempts.current++
          const delay = wasStable
            ? Math.min(800 + reconnectAttempts.current * 400, 4000)
            : Math.min(1000 * Math.pow(2, reconnectAttempts.current - 1), 12000)
          if (reconnectAttempts.current >= maxReconnectAttempts - 1) {
            bindEnterRetry('\r\n\x1b[1;33mConnection paused — press Enter to reconnect\x1b[0m\r\n')
            return
          }
          const msg = wasStable
            ? null
            : `\r\n\x1b[1;33mReconnecting (${reconnectAttempts.current}/${maxReconnectAttempts})...\x1b[0m\r\n`
          scheduleReconnect(delay, msg)
        }
        ws.onerror = () => {
          connectingRef.current = false
        }
      }

      const onVisibility = () => {
        if (document.hidden) return
        if (pauseUntilVisibleRef.current || (wsRef.current?.readyState !== WebSocket.OPEN && !connectingRef.current)) {
          pauseUntilVisibleRef.current = false
          reconnectAttempts.current = 0
          reconnectMsgShown.current = false
          connectWs()
        }
      }
      document.addEventListener('visibilitychange', onVisibility)

      connectWs()

      term.onData((data) => {
        if (wsRef.current?.readyState !== WebSocket.OPEN) return
        if (data === '\r' || data === '\n') {
          const cmd = inputBufferRef.current.trim()
          inputBufferRef.current = ''
          if (cmd && blockedPatterns.length) {
            for (const part of cmd.split(/\s*(?:;|&&|\|\||\|)\s*/)) {
              for (const { pattern, label: lbl } of blockedPatterns) {
                if (pattern.test(part.trim())) {
                  term.write(`\r\n\x1b[1;31m⛔ Command blocked: ${lbl}\x1b[0m\r\n`)
                  wsRef.current.send(JSON.stringify({ input: '\x03' }))
                  return
                }
              }
            }
          }
          wsRef.current.send(JSON.stringify({ input: data }))
        } else if (data === '\x7f' || data === '\b') {
          inputBufferRef.current = inputBufferRef.current.slice(0, -1)
          wsRef.current.send(JSON.stringify({ input: data }))
        } else if (data === '\x03' || data === '\x15') {
          inputBufferRef.current = ''
          wsRef.current.send(JSON.stringify({ input: data }))
        } else {
          inputBufferRef.current += data
          wsRef.current.send(JSON.stringify({ input: data }))
        }
      })

      term.onResize(() => scheduleResize())

      const ro = typeof ResizeObserver !== 'undefined'
        ? new ResizeObserver(() => {
            if (!disposed) {
              fitAddon.fit()
              scheduleResize()
            }
          })
        : null
      ro?.observe(mountNode)

      const handleWindowResize = () => {
        if (!disposed) {
          fitAddon.fit()
          scheduleResize()
        }
      }
      window.addEventListener('resize', handleWindowResize)

      cleanup = () => {
        disposed = true
        channelRef.current.close()
        setEditorFile(null)
        document.removeEventListener('visibilitychange', onVisibility)
        if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current)
        if (resizeDebounceRef.current) clearTimeout(resizeDebounceRef.current)
        ro?.disconnect()
        window.removeEventListener('resize', handleWindowResize)
        const ws = wsRef.current
        if (ws) {
          if (ws._readyFallback) clearTimeout(ws._readyFallback)
          if (ws._stableTimer) clearTimeout(ws._stableTimer)
          if (ws._clientPing) clearInterval(ws._clientPing)
          ws.onclose = null
          ws.close(1000)
        }
        wsRef.current = null
        term.dispose()
        xtermRef.current = null
        fitAddonRef.current = null
      }
    }

    init()
    return () => {
      disposed = true
      cleanup()
    }
    // `session` is deliberately destructured into the four fields this effect
    // actually reads (:235-237, :276) rather than listed whole: the object is a
    // fresh identity on every poll of the session detail endpoint, so depending
    // on it would remount the terminal every few seconds. `onReady` is read
    // through onReadyRef for the reasons documented at its declaration.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, session?.status, session?.container_id, session?.instance_id, session?.provider, hostKey, tab, mountReady])

  useEffect(() => {
    if (fitAddonRef.current) {
      requestAnimationFrame(() => fitAddonRef.current?.fit())
    }
  }, [layoutKey])

  useEffect(() => {
    const term = xtermRef.current
    if (!term) return
    term.options.fontSize = fontSize
    requestAnimationFrame(() => fitAddonRef.current?.fit())
  }, [fontSize])

  useEffect(() => {
    const term = xtermRef.current
    if (!term?.options) return
    Object.assign(term.options, xtermPrefs(prefs, { fontSize, cursorStyle: 'bar' }))
  }, [prefs, fontSize])

  // A pane hidden behind another tab has no size: fit it again, and take the keyboard, when it is shown.
  useEffect(() => {
    if (!visible) return
    requestAnimationFrame(() => {
      fitAddonRef.current?.fit()
      const editing = paneRef.current?.querySelector('.cm-content')
      if (editing) editing.focus()
      else xtermRef.current?.focus?.()
    })
  }, [visible])

  return (
    <div ref={paneRef} className="relative min-h-0 min-w-0 h-full">
      <div ref={mountRef} className="min-h-0 min-w-0 h-full p-0.5 touch-manipulation" style={{ background: theme.background }} />
      {editorFile && (
        <LazyTerminalEditor
          key={editorFile.id}
          session={editorFile}
          fontSize={fontSize}
          write={(content, options) => channelRef.current.request({ action: 'write', content, ...options })}
          finish={(choice) => channelRef.current.request({ action: 'finish', choice })}
          onClose={closeEditor}
        />
      )}
    </div>
  )
})

const MAX_TABS = 4

/**
 * Terminal for a lab host, with tabs and a split view. Every tab is its own shell session.
 */
function LabTerminal({
  sessionId,
  session,
  hostKey = 'primary',
  label = '',
  isMobile = false,
  blockedCommands = [],
  className = '',
  welcomeHint = '',
  layoutKey,
  onReady,
}, ref) {
  const profile = TERMINAL_PROFILES[inferProfiles(session, hostKey, label)[0]] || TERMINAL_PROFILES.linux
  const [prefs, setPrefs] = useState(loadTerminalPrefs)
  useEffect(() => onTerminalPrefs(setPrefs), [])
  const fontSize = prefs.fontSize ?? (isMobile ? 10 : 13)
  const setFontSize = (next) => saveTerminalPrefs({ fontSize: Math.max(MIN_FONT, Math.min(MAX_FONT, next)) })
  const [finding, setFinding] = useState(false)
  const [query, setQuery] = useState('')
  const [found, setFound] = useState(null)
  const [settings, setSettings] = useState(false)
  const findInput = useRef(null)
  useEffect(() => { if (finding) findInput.current?.focus() }, [finding])
  const [tabs, setTabs] = useState([1])
  const [active, setActive] = useState(1)
  const [split, setSplit] = useState(false)
  const [fullscreen, setFullscreen] = useState(false)
  const [status, setStatus] = useState({})
  const paneRefs = useRef(new Map())

  useImperativeHandle(ref, () => ({
    sendCommand: (text) => paneRefs.current.get(active)?.sendCommand(text) ?? false,
    isConnected: () => paneRefs.current.get(active)?.isConnected() ?? false,
  }), [active])

  // Split shows the active tab beside its neighbour.
  const beside = split && tabs.length > 1 ? tabs[(tabs.indexOf(active) + 1) % tabs.length] : null

  const addTab = () => {
    if (tabs.length >= MAX_TABS) return
    const next = Math.max(...tabs) + 1
    setTabs([...tabs, next])
    setActive(next)
  }

  const closeTab = (id) => {
    if (tabs.length <= 1) return
    const rest = tabs.filter((t) => t !== id)
    paneRefs.current.delete(id)
    setTabs(rest)
    if (active === id) setActive(rest[0])
    if (rest.length < 2) setSplit(false)
  }

  const toggleSplit = () => {
    if (!split && tabs.length < 2) addTab()
    setSplit(!split)
  }

  const search = (text, step) => setFound(paneRefs.current.get(active)?.find(text, step) ?? null)
  const closeFind = () => {
    setFinding(false)
    setFound(null)
    paneRefs.current.get(active)?.focus()
  }

  const button = 'min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded text-surface-400 hover:text-white hover:bg-surface-800'

  return (
    <div className={`flex flex-col min-h-0 min-w-0 ${fullscreen ? 'fixed inset-3 z-[9999] rounded-lg border border-accent-cyan/40 shadow-2xl' : ''} ${className}`}>
      {label && (
        <div className="shrink-0 px-2 py-1 text-[10px] sm:text-xs font-medium text-accent-cyan border-b border-surface-800 bg-surface-900/90">
          {label}
        </div>
      )}
      <div className="shrink-0 flex items-center gap-1 px-2 py-1 bg-surface-900 border-b border-surface-800 overflow-x-auto">
        {tabs.map((id) => (
          <span
            key={id}
            className={`group shrink-0 inline-flex items-center gap-1.5 rounded px-2 py-1 text-[11px] font-medium border ${
              id === active ? 'bg-accent-cyan/15 text-accent-cyan border-accent-cyan/30' : 'bg-surface-950 text-surface-400 border-surface-800 hover:text-white'
            }`}
          >
            <button type="button" className="inline-flex items-center gap-1.5" aria-pressed={id === active} onClick={() => setActive(id)}>
              <span className="font-mono text-[10px] opacity-80">{profile.icon}</span>
              <span>{id === 1 ? profile.label : `${profile.label} ${id}`}</span>
            </button>
            {tabs.length > 1 && (
              <button type="button" className="opacity-50 group-hover:opacity-100 hover:text-white" aria-label={`Close terminal tab ${id}`} onClick={() => closeTab(id)}>
                <X size={10} />
              </button>
            )}
          </span>
        ))}
        {tabs.length < MAX_TABS && (
          <button type="button" className={`shrink-0 ${button}`} title="New terminal tab" aria-label="New terminal tab" onClick={addTab}>
            <Plus size={14} />
          </button>
        )}
        <span className="flex-1" />
        <span className="hidden md:inline text-[10px] text-surface-500 font-mono" aria-live="polite">{status[active] || 'Connecting'}</span>
        <button type="button" className={`min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded ${split ? 'text-accent-cyan bg-accent-cyan/10' : 'text-surface-400 hover:text-white hover:bg-surface-800'}`} title="Split terminal" aria-label="Split terminal" aria-pressed={split} onClick={toggleSplit}>
          <Columns2 size={14} />
        </button>
        <button type="button" className={button} title="Decrease font size" aria-label="Decrease font size" onClick={() => setFontSize(fontSize - 1)}>
          <Minus size={14} />
        </button>
        <button type="button" className={button} title="Increase font size" aria-label="Increase font size" onClick={() => setFontSize(fontSize + 1)}>
          <Plus size={14} />
        </button>
        <button type="button" className={button} title="Find in terminal (Ctrl+Shift+F)" aria-label="Find in terminal" aria-pressed={finding} onClick={() => (finding ? closeFind() : setFinding(true))}>
          <Search size={14} />
        </button>
        <button type="button" className={button} title="Terminal settings" aria-label="Terminal settings" aria-expanded={settings} onClick={() => setSettings((s) => !s)}>
          <Settings size={14} />
        </button>
        <button type="button" className={button} title="Download session log" aria-label="Download session log" onClick={() => paneRefs.current.get(active)?.downloadLog()}>
          <Download size={14} />
        </button>
        <button type="button" className={button} title={fullscreen ? 'Exit full screen' : 'Full screen'} aria-label={fullscreen ? 'Exit full screen' : 'Full screen'} onClick={() => setFullscreen((f) => !f)}>
          {fullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
        </button>
      </div>
      {finding && (
        <form role="search" className="shrink-0 flex items-center gap-1 px-2 py-1 bg-surface-900 border-b border-surface-800" onSubmit={(e) => { e.preventDefault(); search(query, -1) }}>
          <input ref={findInput} aria-label="Find in scrollback" value={query}
            onChange={(e) => { setQuery(e.target.value); search(e.target.value, -1) }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeFind() }
              if (e.key === 'Enter' && e.shiftKey) { e.preventDefault(); search(query, 1) }
            }}
            className="min-w-0 flex-1 rounded border border-surface-700 bg-surface-950 px-2 py-1 text-xs text-white" />
          <span className="text-[11px] text-surface-400 font-mono" role="status">{query && found ? (found.count ? `${found.index + 1}/${found.count}` : 'No match') : ''}</span>
          <button type="submit" className={button} title="Previous match (Enter)" aria-label="Previous match"><ChevronUp size={14} /></button>
          <button type="button" className={button} title="Next match (Shift+Enter)" aria-label="Next match" onClick={() => search(query, 1)}><ChevronDown size={14} /></button>
          <button type="button" className={button} title="Close find (Esc)" aria-label="Close find" onClick={closeFind}><X size={14} /></button>
        </form>
      )}
      {settings && (
        <fieldset className="shrink-0 flex flex-wrap items-center gap-3 px-2 py-1 bg-surface-900 border-b border-surface-800 text-[11px] text-surface-300">
          <legend className="sr-only">Terminal settings, shared by all consoles</legend>
          <label className="flex items-center gap-1">Scrollback
            <select value={prefs.scrollback} onChange={(e) => saveTerminalPrefs({ scrollback: Number(e.target.value) })} className="rounded border border-surface-700 bg-surface-950 px-1 py-1 text-white">
              {SCROLLBACK_SIZES.map((n) => <option key={n} value={n}>{n} lines</option>)}
            </select>
          </label>
          <label className="flex items-center gap-1">Cursor
            <select value={prefs.cursorStyle ?? 'bar'} onChange={(e) => saveTerminalPrefs({ cursorStyle: e.target.value })} className="rounded border border-surface-700 bg-surface-950 px-1 py-1 text-white">
              {CURSOR_STYLES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-1 min-h-[44px]">
            <input type="checkbox" checked={prefs.cursorBlink} onChange={(e) => saveTerminalPrefs({ cursorBlink: e.target.checked })} /> Blinking cursor
          </label>
          <label className="flex items-center gap-1 min-h-[44px]">
            <input type="checkbox" checked={prefs.screenReader} onChange={(e) => saveTerminalPrefs({ screenReader: e.target.checked })} /> Screen reader mode
          </label>
        </fieldset>
      )}
      <div className={`flex-1 min-h-0 grid ${beside ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1'}`}>
        {tabs.map((id) => {
          const shown = id === active || id === beside
          return (
            <div key={id} className={`min-h-0 min-w-0 ${shown ? '' : 'hidden'} ${id === beside ? 'border-t md:border-t-0 md:border-l border-surface-800' : ''}`} style={{ order: id === beside ? 1 : 0 }}>
              <TerminalPane
                ref={(pane) => { if (pane) paneRefs.current.set(id, pane) }}
                sessionId={sessionId}
                session={session}
                hostKey={hostKey}
                tab={id}
                theme={profile.theme}
                fontSize={fontSize}
                prefs={prefs}
                onFind={() => { setActive(id); setFinding(true) }}
                blockedCommands={blockedCommands}
                welcomeHint={id === 1 ? welcomeHint : ''}
                layoutKey={`${layoutKey}:${fullscreen}:${split}`}
                onReady={id === 1 ? onReady : undefined}
                onStatus={(text) => setStatus((all) => (all[id] === text ? all : { ...all, [id]: text }))}
                visible={shown}
              />
            </div>
          )
        })}
      </div>
    </div>
  )
}

function terminalPropsEqual(prev, next) {
  if (prev.sessionId !== next.sessionId || prev.hostKey !== next.hostKey) return false
  if (prev.layoutKey !== next.layoutKey || prev.className !== next.className) return false
  if (prev.label !== next.label || prev.welcomeHint !== next.welcomeHint) return false
  if (prev.isMobile !== next.isMobile) return false
  if (prev.blockedCommands !== next.blockedCommands) return false
  // `onReady` must be compared, even though every caller passes an inline arrow
  // that is unequal on every parent render. Bailing out here skipped the render
  // that refreshes `onReadyRef`, so the ref kept the arrow from mount and the
  // terminal reported readiness for the previously-active host — the queued
  // command then flushed into the wrong pane. Letting the render through is
  // cheap (the xterm/WebSocket lifecycle is owned by the init effect, whose deps
  // are unchanged here, so it does NOT re-run); only the ref assignment reruns.
  if (prev.onReady !== next.onReady) return false
  const ps = prev.session
  const ns = next.session
  if (ps === ns) return true
  if (!ps || !ns) return ps === ns
  return ps.status === ns.status
    && ps.provider === ns.provider
    && ps.container_id === ns.container_id
    && ps.instance_id === ns.instance_id
}

export default memo(forwardRef(LabTerminal), terminalPropsEqual)
