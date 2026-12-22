import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { desktopApi } from './api'
import { RefreshCw } from '../ui/eagerIcons'

const POLL_MS = 30 * 60 * 1000
const DISMISS_KEY = 'fixitlab:update-dismissed'

/** Signature of what is currently available, so dismissing hides only THIS set of updates. */
export function updateSignature(res) {
  if (!res) return ''
  const parts = []
  if (res.app?.update_available) parts.push(`app:${res.app.latest}`)
  for (const p of res.packs || []) if (p.update_available && p.compatible) parts.push(`${p.id}:${p.latest}`)
  return parts.join('|')
}

/**
 * Tells the user when updates exist. Checks on launch, every 30 min, and the moment the
 * computer comes back online. Offline is silent (the Settings page explains it).
 */
export default function UpdateBanner() {
  const navigate = useNavigate()
  const [sig, setSig] = useState('')
  const [dismissed, setDismissed] = useState(() => { try { return localStorage.getItem(DISMISS_KEY) || '' } catch { return '' } })
  const toasted = useRef('')

  useEffect(() => {
    let cancelled = false
    const run = async (force) => {
      try {
        const res = force ? await desktopApi.checkUpdates() : await desktopApi.updates()
        if (cancelled) return
        const s = res.any_update ? updateSignature(res) : ''
        setSig(s)
        if (s && toasted.current !== s && s !== dismissed) {
          toasted.current = s
          toast('A FixItLab update is available', { icon: '⬇️', id: 'fxl-update', duration: 6000 })
        }
      } catch { /* offline or backend restarting: stay quiet */ }
    }
    run(true)
    const timer = setInterval(() => run(true), POLL_MS)
    const onOnline = () => run(true)
    window.addEventListener('online', onOnline)
    return () => { cancelled = true; clearInterval(timer); window.removeEventListener('online', onOnline) }
  }, [dismissed])

  if (!sig || sig === dismissed) return null
  const dismiss = () => { try { localStorage.setItem(DISMISS_KEY, sig) } catch { /* private mode */ } setDismissed(sig) }
  return (
    <div role="status" className="fixed bottom-4 right-4 z-50 max-w-sm rounded-xl border border-accent-cyan/40 bg-[#0d1224] shadow-xl p-4">
      <p className="m-0 text-sm font-semibold text-white flex items-center gap-2"><RefreshCw size={14} /> Update available</p>
      <p className="m-0 mt-1 text-xs text-surface-300">New scenarios or app improvements are ready to install.</p>
      <div className="flex gap-2 mt-3">
        <button className="btn-primary text-xs" onClick={() => { navigate('/desktop'); dismiss() }}>Review</button>
        <button className="btn-secondary text-xs" onClick={dismiss}>Later</button>
      </div>
    </div>
  )
}
