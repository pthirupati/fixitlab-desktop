import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { isWorkScreen } from './quietScreens'
import { desktopApi } from './api'
import { useDataStore } from '../store/dataStore'

/**
 * After an app update the engine re-seeds the lab catalog in the background for a few minutes.
 * Say so, otherwise the old (smaller) lab lists look like missing content.
 */
const LIST_PAGES = /^\/(dashboard|technologies(\/[^/]+)?|scenarios|certifications|journeys|projects|tutorials)\/?$/

export default function ContentRefreshNotice() {
  const [job, setJob] = useState(null)
  const { pathname } = useLocation()

  useEffect(() => {
    let cancelled = false
    let timer
    const poll = async (id) => {
      const next = await desktopApi.job(id)
      if (cancelled) return
      setJob(next)
      if (next.state === 'running') timer = setTimeout(() => poll(id).catch(() => setJob(null)), 2000)
      else {
        useDataStore.getState().invalidateTechnologies()
        // Pages keep their own copy of the lists. Reloading a list page loses nothing;
        // anywhere else (a running lab) the button below is left to the user.
        if (next.state === 'done' && LIST_PAGES.test(window.location.pathname)) window.location.reload()
      }
    }
    ;(async () => {
      const { needs_refresh: stale } = await desktopApi.catalog()
      if (!stale || cancelled) return
      const started = await desktopApi.refreshCatalog() // returns the job already running, if any
      if (cancelled) return
      setJob(started)
      await poll(started.id)
    })().catch(() => {}) // the Settings page still offers "Apply now"
    return () => { cancelled = true; clearTimeout(timer) }
  }, [])

  // The success note gets out of the way by itself: it sits over page buttons.
  const done = job?.state === 'done'
  useEffect(() => {
    if (!done) return undefined
    const t = setTimeout(() => setJob(null), 10000)
    return () => clearTimeout(t)
  }, [done])

  if (!job || isWorkScreen(pathname)) return null
  const running = job.state === 'running'
  return (
    <div role="status" className="fixed bottom-3 left-1/2 -translate-x-1/2 z-[96] flex items-center gap-3 max-w-[min(92vw,560px)] rounded-xl border border-surface-700 bg-surface-900 px-4 py-2.5 text-sm text-surface-200 shadow-2xl">
      <span>
        {running
          ? `Adding the new labs to your library (${Math.round(job.percent || 0)}%). Lists are incomplete until this finishes.`
          : job.state === 'error'
            ? 'The lab library could not be updated. Open Settings & Updates to try again.'
            : 'Your lab library is up to date.'}
      </span>
      {!running && (
        <button type="button" className="btn-secondary text-xs px-3 py-1.5"
          onClick={() => (job.state === 'error' ? setJob(null) : window.location.reload())}>
          {job.state === 'error' ? 'Dismiss' : 'Reload lists'}
        </button>
      )}
    </div>
  )
}
