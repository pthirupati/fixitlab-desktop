import { useEffect, useState } from 'react'
import { MemoryRouter, Routes, Route, UNSAFE_LocationContext, UNSAFE_RouteContext } from 'react-router-dom'
import { Cloud, RotateCcw } from 'lucide-react'
import api from '../../api/client'
import LabChromeBar from '../lab/LabChromeBar'
import AwsConsole from './AwsConsole'
import { useAwsStore } from './store/awsStore'
import { takeAwsDeepLink } from '../../utils/awsDeepLink'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { simPanelRoot } from '../../utils/simLayout'
import '../../styles/lab-chrome.css'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

const ROOT_ROUTE_CONTEXT = { outlet: null, matches: [], isDataRoute: false }

/**
 * The simulated console keeps its own in-memory URL (/aws-sim/...), separate from the app's address bar. React Router
 * refuses a <Router> inside another <Router> (every AWS lab crashed with "You cannot render a <Router> inside another
 * <Router>" when LabRunner, which lives under the app's BrowserRouter, mounted it), so hide the outer location and route
 * contexts from the console's own MemoryRouter.
 */
export function IsolatedMemoryRouter({ initialEntries, children }) {
  return (
    <UNSAFE_LocationContext.Provider value={null}>
      <UNSAFE_RouteContext.Provider value={ROOT_ROUTE_CONTEXT}>
        <MemoryRouter initialEntries={initialEntries}>{children}</MemoryRouter>
      </UNSAFE_RouteContext.Provider>
    </UNSAFE_LocationContext.Provider>
  )
}

/**
 * AWS Console embedded in LabRunner with full lab chrome (Hints, Check, timer, Stop).
 * Terminal panel is toggled from LabRunner's SimWithTerminal wrapper — console is primary.
 */
export default function AwsLabOverlay({
  embedded = true,
  onToggleTerminal,
  onExit,
  scenario,
  sessionId,
  onHints,
  onCheck,
  onExtend,
  onStop,
  hintsLabel,
  checkDisabled,
  extendDisabled,
  vmwareHref,
}) {
  // Reset the lab console store to a clean seed BEFORE the console renders, not after.
  // Doing this in a lazy useState initializer means the very first paint is
  // driven by fresh seed state — never a rehydrated old/corrupt v2 blob — so a
  // returning user can't hit a stale-state render crash. The initializer runs
  // exactly once per mount (guarded so it can never throw the mount).
  useState(() => {
    try { useAwsStore.getState().resetSimulation() } catch { /* ignore */ }
    return true
  })

  // "Open in AWS console" from a Terraform apply lands on that resource.
  const [deepLink] = useState(takeAwsDeepLink)

  // Re-seed again if this overlay is reused for a different lab session without
  // a full remount (defensive; the key on the parent boundary already remounts).
  // Also arm the server-side action sync so every mutating console click is
  // mirrored into the graded engine world. Disarm on unmount / session change so
  // a stray later click can't leak into a released session's log.
  useEffect(() => {
    if (!sessionId) return undefined
    try { useAwsStore.getState().resetSimulation() } catch { /* ignore */ }
    // Lab sessions own a clean seed — drop persisted blob so a late rehydrate
    // cannot undo the reset (was a common Lab environment error path).
    try { useAwsStore.persist?.clearStorage?.() } catch { /* ignore */ }
    const slug = `${scenario?.slug || ''}`.toLowerCase()
    if (/vpc-routing|vpc_routing/.test(slug)) {
      try { useAwsStore.getState().hydrateVpcRoutingBroken() } catch { /* ignore */ }
    }
    if (/encrypt|s3-encrypt/.test(slug)) {
      try { useAwsStore.getState().hydrateS3EncryptBroken() } catch { /* ignore */ }
    }
    if (/private-subnet|private_subnet/.test(slug)) {
      try { useAwsStore.getState().hydratePrivateSubnetBroken() } catch { /* ignore */ }
    }
    try { useAwsStore.getState().armLabSync(sessionId) } catch { /* ignore */ }
    try { useAwsStore.getState().setLabSessionId(sessionId) } catch { /* ignore */ }
    // Graded labs (aws-*) own a server-side world: show it, then keep the console and the task list in step with it.
    let poll = null
    try {
      const read = () => useAwsStore.getState().refreshLab(slug)
      read()
      poll = setInterval(() => {
        const st = useAwsStore.getState()
        if (!document.hidden && (st.labGraded || st.labMirrored || st.managedK8s)) read()
      }, 2000)
    } catch { /* ignore */ }
    return () => {
      if (poll) clearInterval(poll)
      try { useAwsStore.getState().disarmLabSync() } catch { /* ignore */ }
      try { useAwsStore.getState().setLabSessionId(null) } catch { /* ignore */ }
    }
  }, [sessionId, scenario?.slug])

  // Defensive: never let a console render throw escape to the parent boundary
  // without a chance to remount. Key forces a clean MemoryRouter on session change.
  const routerKey = `aws-${sessionId || 'anon'}`
  const labGraded = useAwsStore((st) => st.labGraded)
  const labHydrated = useAwsStore((st) => st.labHydrated)
  const labBlock = useAwsStore((st) => st.labBlock)
  const [tasksOpen, setTasksOpen] = useState(true)
  const [resetting, setResetting] = useState(false)
  // Put the lab account back to its starting (broken) state: drop the server-side world, then re-read it.
  const resetLab = async () => {
    if (!sessionId || resetting) return
    setResetting(true)
    try {
      await api.post(`/labs/${sessionId}/restart/`, {}, { silentError: true })
      try { useAwsStore.getState().resetSimulation() } catch { /* ignore */ }
      await useAwsStore.getState().refreshLab(`${scenario?.slug || ''}`.toLowerCase())
      try { useAwsStore.getState().pushFlash('success', 'The lab account was reset to its starting state.') } catch { /* ignore */ }
    } catch {
      try { useAwsStore.getState().pushFlash('error', 'Could not reset the lab. Stop it and start a new session instead.') } catch { /* ignore */ }
    } finally {
      setResetting(false)
    }
  }
  const waitingForWorld = Boolean(sessionId) && (/^aws-/i.test(`${scenario?.slug || ''}`) || Boolean(deepLink)) && !labHydrated

  return (
    <div className={simPanelRoot(embedded, 'bg-[#232f3e]')}>
      <LabChromeBar
        icon={Cloud}
        title="AWS Management Console"
        subtitle={scenario?.title || scenario?.slug || ''}
        accent="#ff9900"
        className="lab-chrome-bar !bg-[#232f3e] !border-b-[#37475a]"
        onExit={onExit || onToggleTerminal}
        onHints={onHints}
        onCheck={onCheck}
        onExtend={onExtend}
        onStop={onStop}
        hintsLabel={hintsLabel}
        checkDisabled={checkDisabled}
        extendDisabled={extendDisabled}
        backLabel={onExit ? 'Close' : 'Terminal'}
        vmwareHref={vmwareHref}
      >
        <DirectoryAccountSignIn console="aws" sessionId={sessionId} />
      </LabChromeBar>
      <div className="flex-1 min-h-0 overflow-hidden flex h-full w-full">
        <div className="flex-1 min-w-0 min-h-0 overflow-hidden aws-embedded-host h-full">
          {waitingForWorld ? (
            <div className="h-full flex items-center justify-center text-sm text-slate-300" data-testid="aws-lab-loading">Preparing the lab account...</div>
          ) : (
            <IsolatedMemoryRouter key={routerKey} initialEntries={[deepLink || '/aws-sim/console/home']}>
              <Routes>
                <Route path="/aws-sim/*" element={<AwsConsole embedded />} />
              </Routes>
            </IsolatedMemoryRouter>
          )}
        </div>
        {labGraded && labBlock && tasksOpen && (
          <SimLabTasksPanel footer={(
            <button type="button" onClick={resetLab} disabled={resetting} data-testid="aws-reset-lab"
              className="mt-2 inline-flex items-center gap-1 text-xs border rounded px-2 py-1" style={{ borderColor: '#e3e6e6', color: '#232f3e' }}>
              <RotateCcw size={12} /> {resetting ? 'Resetting...' : 'Reset lab account'}
            </button>
          )} lab={labBlock} title={scenario?.title || 'Lab tasks'} onCollapse={() => setTasksOpen(false)}
            testPrefix="aws" accent="#c45500" border="#e3e6e6" ink="#232f3e" />
        )}
        {labGraded && labBlock && !tasksOpen && (
          <button type="button" className="shrink-0 w-8 text-[11px] text-white bg-[#37475a] hover:bg-[#485769]" style={{ writingMode: 'vertical-rl' }}
            onClick={() => setTasksOpen(true)} data-testid="aws-open-tasks">Lab tasks {labBlock.done}/{labBlock.total}</button>
        )}
      </div>
    </div>
  )
}
