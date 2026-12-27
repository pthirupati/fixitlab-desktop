import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { desktopApi } from './api'

const POLL_MS = 30 * 1000

/**
 * Live connectivity to the UPDATE SERVICE (not merely "a network exists").
 * green = the update service answered, red = it did not (offline, or the service is down).
 */
export function useConnectivity({ enabled = true } = {}) {
  const [state, setState] = useState({ checking: true, online: null, internet: null, error: '', latency: null })
  const check = useCallback(async () => {
    setState((s) => ({ ...s, checking: true }))
    try {
      const r = await desktopApi.connectivity()
      setState({ checking: false, online: !!r.update_service, internet: !!r.internet, error: r.error || '', latency: r.latency_ms })
    } catch {
      setState({ checking: false, online: false, internet: false, error: 'The app engine did not answer', latency: null })
    }
  }, [])
  useEffect(() => {
    if (!enabled) return undefined
    check()
    // Each check makes the engine call the update service: not worth it for a window nobody sees.
    const t = setInterval(() => { if (document.visibilityState !== 'hidden') check() }, POLL_MS)
    const onVisible = () => { if (document.visibilityState === 'visible') check() }
    document.addEventListener('visibilitychange', onVisible)
    const on = () => check()
    const off = () => setState({ checking: false, online: false, internet: false, error: 'No internet connection', latency: null })
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    return () => {
      clearInterval(t)
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
    }
  }, [check, enabled])
  return { ...state, recheck: check }
}

export function connectionLabel(c) {
  if (c.online === null) return 'Checking…'
  if (c.online) return 'Online'
  return 'Offline'
}

export function connectionDetail(c) {
  if (c.online === null) return 'Checking the update service…'
  if (c.online) return `Connected to the update service${c.latency ? ` (${c.latency} ms)` : ''}. Everything also works offline.`
  return `${c.error || 'Cannot reach the update service'}. All labs and scenarios keep working; updates need a connection.`
}

export default function ConnectionBadge({ conn, to = '/desktop', compact = false }) {
  const own = useConnectivity({ enabled: !conn }) // a caller that passes `conn` is already polling
  const c = conn || own
  const online = c.online === true
  const color = c.online === null ? 'bg-surface-500' : online ? 'bg-emerald-400' : 'bg-red-500'
  const text = c.online === null ? 'text-surface-300' : online ? 'text-emerald-300' : 'text-red-300'
  return (
    <Link
      to={to}
      title={connectionDetail(c)}
      aria-label={`${connectionLabel(c)}. ${connectionDetail(c)}`}
      data-testid="connection-badge"
      className={`inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 min-h-[34px] text-xs font-semibold ${text} hover:bg-white/[0.08]`}
    >
      <span className={`h-2.5 w-2.5 rounded-full ${color} ${c.checking ? 'animate-pulse' : ''}`} aria-hidden="true" />
      {!compact && <span>{connectionLabel(c)}</span>}
    </Link>
  )
}
