import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { retentionApi } from '../../api/retention'
import { takeTicket } from './takeTicket'

export const POLL_MS = 15000

/**
 * The page that goes off during a shift, on whichever screen the learner is on. It takes its own strip of the layout,
 * so it pushes the screen down instead of covering tabs or controls. Silent when no shift is running.
 */
export default function ShiftPager() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [state, setState] = useState(null)

  const refresh = useCallback(() => {
    Promise.resolve(retentionApi.shift()).then((data) => setState(data || null)).catch(() => {})
  }, [])

  useEffect(() => { refresh() }, [refresh, pathname])
  useEffect(() => {
    if (!state?.active) return undefined
    const timer = setInterval(refresh, POLL_MS)
    return () => clearInterval(timer)
  }, [state?.active, refresh])

  const page = state?.page
  // The shift page lists the same ticket; a second copy over it would only be in the way.
  if (!page || pathname === '/shift') return null

  const later = () => retentionApi.shiftAction('acknowledge', { key: page.key }).then(setState).catch(() => {})
  const take = async () => {
    try {
      await takeTicket(page, navigate, pathname)
      await later()
    } catch (error) {
      toast.error(error?.response?.data?.error || 'The lab could not be started')
    }
  }

  return (
    <div role="alertdialog" aria-label="Page" data-testid="shift-page"
      className="relative z-[100] shrink-0 w-full flex flex-wrap items-center gap-x-4 gap-y-1 border-y border-accent-red bg-surface-900 px-4 py-2 text-sm">
      <p className="font-semibold text-accent-red m-0">Pager: P{page.priority} {page.kind === 'returned' ? 'returned ticket' : 'new ticket'}</p>
      <p className="text-surface-100 m-0">{page.title}</p>
      {page.reason && <p className="text-xs text-surface-400 m-0">{page.reason}</p>}
      <p className="text-xs text-surface-500 m-0">Your current lab is paused, not lost, if you take this now.</p>
      <div className="flex gap-2 ml-auto">
        <button type="button" className="btn-primary text-xs" onClick={take}>Take it now</button>
        <button type="button" className="btn-secondary text-xs" onClick={later}>Leave it in the queue</button>
      </div>
    </div>
  )
}
