import { useState } from 'react'
import { dellemcApi } from '../../api/dellemc'
import LabChromeBar from '../lab/LabChromeBar'
import {
  LogIn, HardDrive, Layers, Network, Users, Server, AlertTriangle, Terminal, Eye, Boxes, LayoutDashboard,
  Gauge, Camera, Cable, Shield, ListChecks, Sliders, Activity, Archive, Cpu, CircuitBoard,
} from 'lucide-react'
import { simPanelRoot } from '../../utils/simLayout'
import { SimSidebar, SimBreadcrumbs, useSimSession, SimLoginGateCard } from '../sim/shared'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { renderDellEmcPage } from './DellEmcPages'
import '../../styles/sim-products.css'
import './dellemc.css'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

/* SIMULATED-CREDENTIAL: lab-console flavour, not a real secret. Shown to the
   learner on screen (with an autofill button) so the fake console feels real, and
   the gate is bypassed entirely once a provisioned lab session exists. Grants no
   access to anything. Secret scanners should allowlist this marker rather than
   flagging these lines. See docs/AUDIT_2026_08_TODO.md §Y2e. */
const DE_LAB_USER = 'lab_dellemc'
const DE_LAB_PASS = 'lab_dellemc@123'
const ACCENT = '#0072c6'

const SIDEBAR = [
  { key: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  {
    key: 'storage', label: 'Storage', items: [
      { key: 'arrays', label: 'Arrays & SRP', icon: Server },
      { key: 'storage-groups', label: 'Storage groups', icon: Layers },
      { key: 'volumes', label: 'Volumes', icon: HardDrive },
    ],
  },
  {
    key: 'hostsGroup', label: 'Host connectivity', items: [
      { key: 'hosts', label: 'Hosts', icon: Users },
      { key: 'zoning', label: 'Fabric zoning', icon: Cable },
      { key: 'port-groups', label: 'Port groups', icon: Network },
      { key: 'vmware', label: 'VMware connections', icon: Server },
      { key: 'masking-views', label: 'Masking views', icon: Eye },
    ],
  },
  {
    key: 'protection', label: 'Data protection', items: [
      { key: 'snapshots', label: 'Snapshots (SnapVX)', icon: Camera },
      { key: 'srdf', label: 'SRDF', icon: Boxes },
    ],
  },
  {
    key: 'platforms', label: 'Other Dell platforms', items: [
      { key: 'powerstore', label: 'PowerStore', icon: Boxes },
      { key: 'datadomain', label: 'Data Domain', icon: Archive },
      { key: 'vxrail', label: 'VxRail', icon: Cpu },
      { key: 'idrac', label: 'iDRAC', icon: CircuitBoard },
    ],
  },
  {
    key: 'system', label: 'System', items: [
      { key: 'ports', label: 'Front-end ports', icon: Network },
      { key: 'performance', label: 'Performance', icon: Gauge },
      { key: 'security', label: 'Security', icon: Shield },
      { key: 'activity', label: 'Activity', icon: Activity },
      { key: 'simulator', label: 'Lab controls', icon: Sliders },
    ],
  },
]

export default function DellEmcSimulator({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false, vmwareHref = null,
}) {
  const slug = scenario?.slug || ''
  const { state, loading, busy, run } = useSimSession(sessionId, slug, dellemcApi)
  const [nav, setNav] = useState('dashboard')
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')
  const [loginError, setLoginError] = useState('')
  const [tasksOpen, setTasksOpen] = useState(() => {
    try { return window.localStorage.getItem('de-tasks-open') !== '0' } catch { return true }
  })
  const setTasksPanel = (open) => {
    setTasksOpen(open)
    try { window.localStorage.setItem('de-tasks-open', open ? '1' : '0') } catch { /* private mode */ }
  }

  const st = state?.state || {}
  const loggedIn = st?.session?.logged_in
  const goal = st?.goal || {}

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: embedded ? (onToggleTerminal || undefined) : onExit,
    hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : 'Terminal',
    vmwareHref,
  }

  const sidebar = st.vmware ? SIDEBAR : SIDEBAR.map((sec) => (sec.items ? { ...sec, items: sec.items.filter((i) => i.key !== 'vmware') } : sec))
  const flatNav = SIDEBAR.flatMap((g) => (g.items ? g.items : [g]))
  const breadcrumbs = [{ label: st?.summary?.array || 'Array', onClick: () => setNav('dashboard') }]
  if (nav !== 'dashboard') breadcrumbs.push({ label: flatNav.find((n) => n.key === nav)?.label || nav })

  if (!loading && state && !loggedIn) {
    const submitLogin = (e) => {
      e.preventDefault()
      if (busy) return
      const u = loginUser.trim().toLowerCase()
      const ok = (u === DE_LAB_USER && loginPass === DE_LAB_PASS) || (u === 'admin' && loginPass === 'admin')
      if (ok) {
        setLoginError('')
        run(() => dellemcApi.login(sessionId), 'Signed in')
      } else {
        setLoginError(`Invalid credentials. Use ${DE_LAB_USER} / ${DE_LAB_PASS} for training labs.`)
      }
    }
    return (
      <div className={simPanelRoot(embedded, 'bg-[#04213f]')}>
        <LabChromeBar title="Dell EMC Unisphere" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-4">
          <SimLoginGateCard title="Sign in to Dell EMC" onClose={onExit} className="bg-white rounded-lg shadow-2xl w-full max-w-[400px] overflow-hidden">
            <div className="px-6 py-4 text-white font-semibold flex items-center gap-2" style={{ background: ACCENT }}>
              <HardDrive size={18} /> Unisphere for PowerMax
            </div>
            <form onSubmit={submitLogin} className="p-6 space-y-4">
              <p className="text-sm text-slate-600">Sign in to the Dell EMC Unisphere training array.</p>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Username</label>
                <input aria-label="Username" value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus autoComplete="username"
                  placeholder={DE_LAB_USER}
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Password</label>
                <input aria-label="Password" type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)} autoComplete="current-password"
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none" />
              </div>
              {loginError && (
                <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded px-3 py-2">{loginError}</p>
              )}
              <button type="submit" disabled={busy}
                className="de-btn-primary w-full py-2 flex items-center justify-center gap-2">
                <LogIn size={16} /> Sign In
              </button>
              <button type="button"
                onClick={() => { setLoginUser(DE_LAB_USER); setLoginPass(DE_LAB_PASS); setLoginError('') }}
                className="w-full py-1.5 text-xs text-slate-600 border border-slate-300 rounded hover:bg-slate-50">
                Use lab credentials (autofill)
              </button>
              <p className="text-[10px] text-slate-500 text-center pt-2 border-t border-slate-100">
                Training credentials: <span className="font-mono text-slate-700">{DE_LAB_USER}</span> / <span className="font-mono text-slate-700">{DE_LAB_PASS}</span>
              </p>
            </form>
          </SimLoginGateCard>
        </div>
      </div>
    )
  }

  return (
    <div className={simPanelRoot(embedded, 'de-shell sim-product')}>
      <LabChromeBar title={`Unisphere · ${st?.summary?.version || 'PowerMax 10.2'}`} subtitle={scenario?.title || slug}
        accent={ACCENT} className="lab-chrome-bar !bg-[#0072c6]" {...chromeProps}>
        <DirectoryAccountSignIn console="dellemc" sessionId={sessionId} />
        {st.lab && (
          <button type="button" className="lab-chrome-btn flex items-center gap-1" aria-pressed={tasksOpen} onClick={() => setTasksPanel(!tasksOpen)}>
            <ListChecks size={13} /> Tasks {st.lab.done}/{st.lab.total}
          </button>
        )}
        {onToggleTerminal && (
          <button type="button" className="lab-chrome-btn flex items-center gap-1" onClick={onToggleTerminal}>
            <Terminal size={13} /> {simTerminalOpen ? 'Hide terminal' : 'Terminal'}
          </button>
        )}
      </LabChromeBar>

      {goal.objective && (
        <div className="sim-goal-banner">
          <AlertTriangle size={14} className="shrink-0" />
          <span><strong>{goal.title}:</strong> {goal.objective}</span>
        </div>
      )}

      {st?.session?.role && st.session.role !== 'Admin' && (
        <div role="status" data-testid="de-role-banner" className="px-4 py-1.5 text-xs bg-slate-800 text-slate-100 border-b border-black/20">
          Signed in as {st.session.user} ({st.session.role}): actions outside this role will be refused.
        </div>
      )}
      <div className="px-4 py-2 bg-[#023a68] border-b border-black/20 flex items-center justify-between">
        <SimBreadcrumbs items={breadcrumbs} className="!text-slate-300" />
        <span className="text-xs text-slate-300" data-testid="de-header-user">{st?.session?.user || 'admin'} · {st?.session?.role || 'Admin'}</span>
      </div>

      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={sidebar} activeKey={nav} onSelect={setNav} accent={ACCENT}
          className="!w-[220px] !bg-[#04213f] de-sidebar" />
        <main className="flex-1 overflow-auto p-5 bg-[#f2f5f9]">{renderDellEmcPage({ nav, st, sessionId, busy, run })}</main>
        {st.lab && tasksOpen && <SimLabTasksPanel lab={st.lab} title={st.goal?.title} onCollapse={() => setTasksPanel(false)} testPrefix="de" accent={ACCENT} border="#d7e0ec" ink="#0b1d33" />}
      </div>
    </div>
  )
}
