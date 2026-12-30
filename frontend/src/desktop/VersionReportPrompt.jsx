import { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { desktopApi, errMsg, openExternal } from './api'

export const VERSION_REPORT_PRIVACY_URL = 'https://fixitlab-desktop.vercel.app/privacy'

/**
 * Asks once whether the app may report its version. A small card that blocks nothing;
 * until it is answered nothing is sent, and it can be changed in Settings.
 */
export default function VersionReportPrompt() {
  const [ask, setAsk] = useState(false)

  useEffect(() => {
    let active = true
    Promise.resolve()
      .then(() => desktopApi.getSetup())
      .then((cfg) => { if (active && cfg?.version_report === '') setAsk(true) })
      .catch(() => {}) // asked another time
    return () => { active = false }
  }, [])

  const answer = async (value) => {
    setAsk(false)
    try {
      await desktopApi.saveSetup({ version_report: value })
    } catch (e) {
      toast.error(errMsg(e))
    }
  }

  if (!ask) return null
  return (
    <aside role="region" aria-labelledby="version-report-title"
      className="fixed bottom-4 right-4 z-[70] max-w-sm glass-card rounded-2xl p-4 text-white shadow-xl">
      <h2 id="version-report-title" className="text-sm font-semibold m-0">Share your app version?</h2>
      <p className="text-xs text-surface-300 mt-2 mb-0">
        If you say yes, FixItLab sends its version number and your operating system (macOS, Windows or Linux), once a
        month and after an update (then also the version you updated from), so we know which versions are in use. No name,
        id or anything else. Off unless you say yes; you can change it in Settings.{' '}
        <button type="button" className="underline text-accent-cyan" onClick={() => openExternal(VERSION_REPORT_PRIVACY_URL)}>Privacy</button>
      </p>
      <div className="flex justify-end gap-2 mt-3">
        <button type="button" className="btn-secondary text-sm" onClick={() => answer('no')}>No thanks</button>
        <button type="button" className="btn-secondary text-sm" onClick={() => answer('yes')}>Yes, share it</button>
      </div>
    </aside>
  )
}
