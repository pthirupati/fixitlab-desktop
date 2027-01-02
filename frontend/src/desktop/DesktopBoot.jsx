import { useCallback, useEffect, useState } from 'react'
import { desktopApi } from './api'
import SetupWizard from './SetupWizard'
import VersionReportPrompt from './VersionReportPrompt'
import { useLocation } from 'react-router-dom'
import { isWorkScreen } from './quietScreens'
import { restoreUiState, startUiSync } from './uiState'
import { Spinner } from './ui'

const MAX_WAIT_MS = 90_000

/**
 * Tells the engine the app really is on screen, which is what an update waits for before it
 * trusts the new version. Drawn beside the app, so a UI that crashes on start never sends it.
 */
export function StartedPing() {
  useEffect(() => {
    const timer = setTimeout(() => { Promise.resolve(desktopApi.started?.()).catch(() => {}) }, 2000)
    return () => clearTimeout(timer)
  }, [])
  return null
}

/**
 * Gate in front of the whole app: waits for the local backend (it may still be
 * starting), runs the first-run wizard once, then renders the app.
 */
/** A question that can wait is not asked over a lab or a lesson. */
function NotOverWork({ children }) {
  return isWorkScreen(useLocation().pathname) ? null : children
}

export default function DesktopBoot({ children }) {
  const [phase, setPhase] = useState('loading') // loading | wizard | ready | failed
  const [attempt, setAttempt] = useState(0)

  const boot = useCallback(async (signal) => {
    const started = Date.now()
    while (!signal.aborted) {
      try {
        const st = await desktopApi.status()
        // Preferences first: the window's storage is empty if the engine had to use another port.
        if (await restoreUiState()) { window.location.reload(); return }
        if (!signal.aborted) startUiSync(signal)
        if (!signal.aborted) setPhase(st.setup_complete ? 'ready' : 'wizard')
        return
      } catch {
        if (Date.now() - started > MAX_WAIT_MS) { if (!signal.aborted) setPhase('failed'); return }
        await new Promise((r) => setTimeout(r, 800))
      }
    }
  }, [])

  useEffect(() => {
    const ac = new AbortController()
    setPhase('loading')
    boot(ac.signal)
    return () => ac.abort()
  }, [boot, attempt])

  if (phase === 'loading') {
    return (
      <div className="min-h-screen bg-surface-950 text-white flex flex-col items-center justify-center gap-3">
        <Spinner className="text-accent-cyan" />
        <p className="text-sm text-surface-400 m-0">Starting FixItLab…</p>
      </div>
    )
  }
  if (phase === 'failed') {
    return (
      <div className="min-h-screen bg-surface-950 text-white flex flex-col items-center justify-center gap-3 p-6 text-center">
        <h1 className="text-xl font-bold m-0">FixItLab could not start</h1>
        <p className="text-sm text-surface-400 max-w-md m-0">
          The local engine did not respond. Close and reopen the app. If it keeps happening, the log is in the data folder under <code>logs/fixitlab.log</code>.
        </p>
        <button className="btn-primary text-sm" onClick={() => setAttempt((a) => a + 1)}>Try again</button>
      </div>
    )
  }
  if (phase === 'wizard') return <><SetupWizard onDone={() => setPhase('ready')} /><StartedPing /></>
  return <>{children}<NotOverWork><VersionReportPrompt /></NotOverWork></>
}
