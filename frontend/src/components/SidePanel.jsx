import { Suspense, useCallback, useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { Maximize2, Minimize2, X } from 'lucide-react'
import { useSidePanel } from '../store/sidePanelStore'
import { lazyWithRetry } from '../utils/lazyWithRetry'
import ResizeHandle from './layout/ResizeHandle'
import { usePersistentState } from '../hooks/usePersistentState'
import ErrorBoundary from './ErrorBoundary'

const JiraTicketPage = lazyWithRetry(() => import('../pages/JiraTicketPage'))
const VMwareSimulator = lazyWithRetry(() => import('../pages/vmware/VMwareSimulator'))
const SessionReplay = lazyWithRetry(() => import('../pages/SessionReplay'))

const TITLES = { jira: 'Jira ticket', vmware: 'vCenter', replay: 'Session replay' }
const DEFAULT_WIDTH = { jira: 620, vmware: 1100, replay: 760 }

export default function SidePanel() {
  const panel = useSidePanel((s) => s.panel)
  const close = useSidePanel((s) => s.close)
  const { pathname } = useLocation()
  const [widths, setWidths] = usePersistentState('fixitlab_sidepanel_width', {})
  const [maximized, setMaximized] = useState(false)
  const [viewport, setViewport] = useState(() => (typeof window === 'undefined' ? 1648 : window.innerWidth))

  useEffect(() => {
    const onResize = () => setViewport(window.innerWidth)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  // The panel belongs to the page it was opened from.
  useEffect(() => { close() }, [pathname, close])
  useEffect(() => { setMaximized(false) }, [panel?.type])

  useEffect(() => {
    if (!panel) return undefined
    const onKey = (e) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName) || e.target?.isContentEditable
      if (e.key === 'Escape' && !e.defaultPrevented && !typing) close()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [panel, close])

  const type = panel?.type
  const maxWidth = viewport - 48
  const width = Math.min(maxWidth, widths[type] || DEFAULT_WIDTH[type] || 620)
  const resize = useCallback((w) => setWidths((prev) => ({ ...prev, [type]: w })), [type, setWidths])

  // Sit beside the page when there is room, so the lab stays fully usable; otherwise overlay it.
  const docked = panel && !maximized && viewport - width >= 1100
  useEffect(() => {
    const root = document.documentElement
    root.style.setProperty('--sidepanel-dock', docked ? `${width}px` : '0px')
    return () => root.style.removeProperty('--sidepanel-dock')
  }, [docked, width])

  if (!panel) return null
  const iconButton = 'p-2 min-h-[36px] min-w-[36px] inline-flex items-center justify-center rounded-lg text-surface-300 hover:text-white hover:bg-surface-800'

  return (
    <aside
      data-testid="side-panel"
      aria-label={TITLES[type]}
      className="fixed inset-y-0 right-0 z-[90] flex bg-surface-950 border-l border-surface-700 shadow-2xl"
      style={{ width: maximized ? '100vw' : width }}
    >
      {!maximized && (
        <ResizeHandle label="Resize side panel" value={width} min={380} max={maxWidth} onChange={resize} edge="left" />
      )}
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="shrink-0 flex items-center gap-2 px-3 py-1.5 border-b border-surface-700 bg-surface-900">
          <p className="m-0 flex-1 truncate text-sm font-semibold text-white">{TITLES[type]}</p>
          <button type="button" className={iconButton} onClick={() => setMaximized((v) => !v)}
            aria-label={maximized ? 'Restore side panel' : 'Maximise side panel'} title={maximized ? 'Restore' : 'Maximise'}>
            {maximized ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
          <button type="button" className={iconButton} onClick={close} aria-label="Close side panel" title="Close (Esc)">
            <X size={16} />
          </button>
        </div>
        <div className="flex-1 min-h-0 overflow-auto">
          <ErrorBoundary key={`${type}:${panel.issueKey || panel.sessionId}`}>
            <Suspense fallback={<p role="status" className="p-6 text-sm text-surface-400">Loading…</p>}>
              {type === 'jira' && <JiraTicketPage embedded issueKey={panel.issueKey} sessionId={panel.sessionId} />}
              {type === 'vmware' && <VMwareSimulator embedded sessionId={panel.sessionId} scenario={panel.scenario} onClose={close} />}
              {type === 'replay' && <SessionReplay embedded sessionId={panel.sessionId} />}
            </Suspense>
          </ErrorBoundary>
        </div>
      </div>
    </aside>
  )
}
