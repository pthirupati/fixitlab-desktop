import { useState } from 'react'
import toast from 'react-hot-toast'
import { netappApi } from '../../api/netapp'
import LabChromeBar from '../lab/LabChromeBar'
import {
  LogIn, Plus, HardDrive, Layers, Network, Shield, Server, AlertTriangle,
  Terminal, Link2, Boxes, Lock, RefreshCw, Database, ShieldAlert,
  LayoutDashboard, Gauge, Users, KeyRound, ListChecks, FolderOpen, FileWarning, Cable,
} from 'lucide-react'
import { simPanelRoot } from '../../utils/simLayout'
import { SimSidebar, SimBreadcrumbs, SimDataTable, SimStatusBadge, SimModal, useSimSession, SimLoginGateCard } from '../sim/shared'
import { renderNetAppV2Page } from './NetAppV2Panels'
import { LabTasksPanel, renderNetAppPage } from './NetAppPages'
import { renderStoragePage } from './NetAppStoragePages'
import '../../styles/sim-products.css'
import './netapp.css'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

/* SIMULATED-CREDENTIAL: lab-console flavour, not a real secret. Shown to the
   learner on screen (with an autofill button) so the fake console feels real, and
   the gate is bypassed entirely once a provisioned lab session exists. Grants no
   access to anything. Secret scanners should allowlist this marker rather than
   flagging these lines. See docs/AUDIT_2026_08_TODO.md §Y2e. */
const NA_LAB_USER = 'lab_netapp'
const NA_LAB_PASS = 'lab_netapp@123'
const ACCENT = '#0f6d5c'

const SIDEBAR = [
  { key: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  {
    key: 'storage', label: 'Storage', items: [
      { key: 'volumes', label: 'Volumes', icon: HardDrive },
      { key: 'luns', label: 'LUNs', icon: HardDrive },
      { key: 'shares', label: 'Shares', icon: FolderOpen },
      { key: 'snapshots', label: 'Snapshots', icon: Shield },
      { key: 'quotas', label: 'Qtrees & quotas', icon: Gauge },
      { key: 'svms', label: 'Storage VMs', icon: Layers },
      { key: 'aggregates', label: 'Tiers (aggregates)', icon: Layers },
      { key: 'exportpolicies', label: 'Export policies', icon: KeyRound },
      { key: 'qos', label: 'Quality of service', icon: Gauge },
    ],
  },
  {
    key: 'network', label: 'Network', items: [
      { key: 'network', label: 'Overview (LIFs)', icon: Network },
      { key: 'ports', label: 'Ethernet ports', icon: Cable },
    ],
  },
  {
    key: 'eventsjobs', label: 'Events & Jobs', items: [
      { key: 'events', label: 'Events', icon: FileWarning },
      { key: 'jobs', label: 'Jobs', icon: ListChecks },
    ],
  },
  {
    key: 'protectionGroup', label: 'Protection', items: [
      { key: 'protection', label: 'Relationships', icon: Shield },
      { key: 'svmdr', label: 'SVM-DR', icon: RefreshCw },
      { key: 'snaplock', label: 'SnapLock', icon: Lock },
    ],
  },
  { key: 'hosts', label: 'Hosts', items: [{ key: 'igroups', label: 'SAN initiator groups', icon: Users }, { key: 'vmware', label: 'VMware connections', icon: Server }] },
  {
    key: 'clusterGroup', label: 'Cluster', items: [
      { key: 'clusters', label: 'Nodes & disks', icon: Server },
      { key: 'flexgroups', label: 'FlexGroups', icon: Boxes },
      { key: 's3', label: 'ONTAP S3', icon: Database },
      { key: 'security', label: 'Security', icon: ShieldAlert },
      { key: 'autosupport', label: 'AutoSupport', icon: FileWarning },
    ],
  },
]

export default function NetAppSimulator({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false, vmwareHref = null,
}) {
  const slug = scenario?.slug || ''
  const { state, loading, busy, run: runRaw } = useSimSession(sessionId, slug, netappApi)
  // One toast at a time: stacked toasts hid the lab goal banner.
  const run = (...a) => { toast.dismiss(); return runRaw(...a) }
  const [nav, setNav] = useState('dashboard')
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')
  const [loginError, setLoginError] = useState('')
  const [lunTarget, setLunTarget] = useState(null)
  const [lunCreate, setLunCreate] = useState(false)
  const [lVol, setLVol] = useState('')
  const [lSize, setLSize] = useState(50)
  const [lName, setLName] = useState('')
  const [lOs, setLOs] = useState('linux')
  const [lunResize, setLunResize] = useState(null)
  const [lNewSize, setLNewSize] = useState(0)
  const [lunGroup, setLunGroup] = useState('')
  const [tasksOpen, setTasksOpen] = useState(() => {
    try { return window.localStorage.getItem('na-tasks-open') !== '0' } catch { return true }
  })
  const setTasksPanel = (open) => {
    setTasksOpen(open)
    try { window.localStorage.setItem('na-tasks-open', open ? '1' : '0') } catch { /* private mode */ }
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

  const flatNav = SIDEBAR.flatMap((g) => (g.items ? g.items : [g]))
  const breadcrumbs = [{ label: st?.summary?.cluster || 'Cluster', onClick: () => setNav('dashboard') }]
  if (nav !== 'dashboard') breadcrumbs.push({ label: flatNav.find((n) => n.key === nav)?.label || nav })

  if (!loading && state && !loggedIn) {
    const submitLogin = (e) => {
      e.preventDefault()
      if (busy) return
      const u = loginUser.trim().toLowerCase()
      const ok = (u === NA_LAB_USER && loginPass === NA_LAB_PASS) || (u === 'admin' && loginPass === 'admin')
      if (ok) {
        setLoginError('')
        run(() => netappApi.login(sessionId), 'Signed in')
      } else {
        setLoginError(`Invalid credentials. Use ${NA_LAB_USER} / ${NA_LAB_PASS} for training labs.`)
      }
    }
    return (
      <div className={simPanelRoot(embedded, 'bg-[#0a2e28]')}>
        <LabChromeBar title="NetApp ONTAP System Manager" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-4">
          <SimLoginGateCard title="Sign in to NetApp" onClose={onExit} className="bg-white rounded-lg shadow-2xl w-full max-w-[400px] overflow-hidden">
            <div className="px-6 py-4 text-white font-semibold flex items-center gap-2" style={{ background: ACCENT }}>
              <HardDrive size={18} /> ONTAP System Manager
            </div>
            <form onSubmit={submitLogin} className="p-6 space-y-4">
              <p className="text-sm text-slate-600">Sign in to the NetApp ONTAP training cluster.</p>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Username</label>
                <input aria-label="Username" value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus autoComplete="username"
                  placeholder={NA_LAB_USER}
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none bg-white text-slate-900 placeholder:text-slate-400" style={{ borderColor: undefined }} />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Password</label>
                <input aria-label="Password" type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)} autoComplete="current-password"
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none bg-white text-slate-900" />
              </div>
              {loginError && (
                <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded px-3 py-2">{loginError}</p>
              )}
              <button type="submit" disabled={busy}
                className="na-btn-primary w-full py-2 flex items-center justify-center gap-2">
                <LogIn size={16} /> Sign In
              </button>
              <button type="button"
                onClick={() => { setLoginUser(NA_LAB_USER); setLoginPass(NA_LAB_PASS); setLoginError('') }}
                className="w-full py-1.5 text-xs text-slate-600 border border-slate-300 rounded hover:bg-slate-50">
                Use lab credentials (autofill)
              </button>
              <p className="text-[10px] text-slate-500 text-center pt-2 border-t border-slate-100">
                Training credentials: <span className="font-mono text-slate-700">{NA_LAB_USER}</span> / <span className="font-mono text-slate-700">{NA_LAB_PASS}</span>
              </p>
            </form>
          </SimLoginGateCard>
        </div>
      </div>
    )
  }

  const sidebar = st.vmware ? SIDEBAR : SIDEBAR.map((sec) => (sec.items ? { ...sec, items: sec.items.filter((i) => i.key !== 'vmware') } : sec))

  const renderContent = () => {
    const storagePage = renderStoragePage({ nav, st, sessionId, busy, run })
    if (storagePage) return storagePage
    const page = renderNetAppPage({ nav, st, sessionId, busy, run })
    if (page) return page
    const v2 = renderNetAppV2Page({ nav, st, sessionId, busy, run })
    if (v2) return v2
    if (nav === 'luns') {
      return (
        <div className="space-y-3">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h2 className="text-lg font-semibold">LUNs</h2>
            <button type="button" className="na-btn-primary flex items-center gap-1" disabled={busy}
              onClick={() => { setLVol((st.volumes || [])[0]?.name || ''); setLSize(50); setLName(''); setLOs('linux'); setLunCreate(true) }}>
              <Plus size={14} /> Create LUN
            </button>
          </div>
          <SimDataTable columns={[
            { key: 'path', label: 'Path', sortable: true },
            { key: 'svm', label: 'SVM', sortable: true },
            { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
            { key: 'os_type', label: 'OS Type', sortable: true },
            { key: 'consumers', label: 'Used by', render: (r) => (r.consumers || []).map((c) => <div key={c} className="text-[11px] text-slate-600">{c}</div>) },
            { key: 'mapped', label: 'Mapped', render: (r) => <SimStatusBadge status={r.mapped ? 'success' : 'warning'} label={r.mapped ? `Mapped: ${(r.igroups || []).join(', ')}` : 'Unmapped'} /> },
            { key: 'actions', label: 'Actions', render: (r) => (
              <div className="flex gap-1 flex-wrap">
                <button type="button" className="na-btn-sm" onClick={(e) => { e.stopPropagation(); setLunTarget(r.path); setLunGroup('') }}>
                  <Link2 size={11} /> Map
                </button>
                <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Resize ${r.path}`}
                  onClick={(e) => { e.stopPropagation(); setLunResize(r.path); setLNewSize(Number(r.size_gb) + 100) }}>Resize</button>
                {(r.igroups || []).map((g) => (
                  <button key={g} type="button" className="na-btn-sm na-btn-outline" aria-label={`Unmap ${g}`} disabled={busy}
                    onClick={(e) => { e.stopPropagation(); run(() => netappApi.unmapLun(sessionId, r.path, g), 'LUN unmapped') }}>
                    Unmap {g}
                  </button>
                ))}
              </div>
            ) },
          ]} rows={st.luns || []} searchKeys={['path']} />
        </div>
      )
    }
    return null
  }

  return (
    <div className={simPanelRoot(embedded, 'na-shell sim-product')}>
      <LabChromeBar title={`ONTAP System Manager · ${st?.summary?.version || '9.14'}`} subtitle={scenario?.title || slug}
        accent={ACCENT} className="lab-chrome-bar !bg-[#0f6d5c]" {...chromeProps}>
        <DirectoryAccountSignIn console="netapp" sessionId={sessionId} />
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

      {st?.session?.role && st.session.role !== 'admin' && (
        <div role="status" data-testid="na-role-banner" className="px-4 py-1.5 text-xs bg-slate-800 text-slate-100 border-b border-black/20">
          {st.session.role === 'readonly'
            ? `Signed in as ${st.session.user} (read-only): you can look at everything, but commands that change the cluster will be refused.`
            : `Signed in as ${st.session.user} (SVM administrator): cluster-level commands (disks, nodes, LIFs, peering, volume move, accounts) will be refused.`}
        </div>
      )}
      <div className="px-4 py-2 bg-[#083f34] border-b border-black/20 flex items-center justify-between">
        <SimBreadcrumbs items={breadcrumbs} className="!text-slate-300" />
        <span className="text-xs text-slate-300" data-testid="na-header-user">{st?.session?.user || 'admin'} · {st?.session?.role || 'admin'}</span>
      </div>

      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={sidebar} activeKey={nav} onSelect={setNav} accent={ACCENT}
          className="!w-[220px] !bg-[#0a2e28] na-sidebar" />
        <main className="flex-1 overflow-auto p-5 bg-[#f2f7f6]">{renderContent()}</main>
        {st.lab && tasksOpen && <LabTasksPanel lab={st.lab} title={st.goal?.title} onCollapse={() => setTasksPanel(false)} />}
      </div>






      <SimModal shellClass="na-shell" open={lunCreate} onClose={() => setLunCreate(false)} title="Create LUN"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setLunCreate(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !lVol} onClick={() => {
            const path = `/vol/${lVol}/${(lName.trim() || `lun_${Date.now().toString(36).slice(-4)}`)}`
            run(() => netappApi.action(sessionId, 'create_lun', { volume: lVol, size_gb: lSize, path, os_type: lOs }), 'LUN created')
            setLunCreate(false)
          }}>Create</button>
        </>}>
        <label className="block text-sm">Volume
          <select aria-label="LUN volume" className="w-full mt-1 border rounded px-2 py-1.5" value={lVol} onChange={(e) => setLVol(e.target.value)}>
            {(st.volumes || []).map((v) => <option key={v.name} value={v.name}>{v.name}</option>)}
          </select>
        </label>
        <label className="block text-sm mt-3">LUN name (optional)
          <input aria-label="LUN name" className="w-full mt-1 border rounded px-2 py-1.5" value={lName} onChange={(e) => setLName(e.target.value)} />
        </label>
        <label className="block text-sm mt-3">Size (GB)
          <input aria-label="LUN size (GB)" type="number" className="w-full mt-1 border rounded px-2 py-1.5" value={lSize} onChange={(e) => setLSize(Number(e.target.value))} />
        </label>
        <label className="block text-sm mt-3">Host operating system
          <select aria-label="LUN OS type" className="w-full mt-1 border rounded px-2 py-1.5" value={lOs} onChange={(e) => setLOs(e.target.value)}>
            <option>linux</option><option>windows</option><option>vmware</option>
          </select>
        </label>
      </SimModal>

      <SimModal shellClass="na-shell" open={!!lunResize} onClose={() => setLunResize(null)} title={`Resize LUN — ${lunResize || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setLunResize(null)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy} onClick={() => {
            run(() => netappApi.action(sessionId, 'resize_lun', { path: lunResize, size_gb: lNewSize }), 'LUN resized')
            setLunResize(null)
          }}>Resize</button>
        </>}>
        <label className="block text-sm">New size (GB)
          <input aria-label="New LUN size (GB)" type="number" className="w-full mt-1 border rounded px-2 py-1.5" value={lNewSize} onChange={(e) => setLNewSize(Number(e.target.value))} />
        </label>
        <p className="text-[11px] text-slate-500 mt-2">A LUN cannot be larger than its volume and cannot be shrunk. Hosts must rescan to see the new size.</p>
      </SimModal>

      <SimModal shellClass="na-shell" open={!!lunTarget} onClose={() => setLunTarget(null)} title={`Map LUN — ${lunTarget || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setLunTarget(null)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !(lunGroup || (st.igroups || [])[0]?.name)} onClick={() => {
            run(() => netappApi.mapLun(sessionId, lunTarget, lunGroup || (st.igroups || [])[0]?.name), 'LUN mapped')
            setLunTarget(null)
          }}>Map</button>
        </>}>
        <label className="block text-sm">Initiator group
          <select aria-label="Initiator group" className="w-full mt-1 border rounded px-2 py-1.5" value={lunGroup || (st.igroups || [])[0]?.name || ''} onChange={(e) => setLunGroup(e.target.value)}>
            {(st.igroups || []).map((g) => <option key={g.name} value={g.name}>{g.name} ({g.initiators.join(', ') || 'no initiators'})</option>)}
          </select>
        </label>
        <p className="text-[11px] text-slate-500 mt-2">Create or edit initiator groups under Hosts &gt; SAN initiator groups.</p>
      </SimModal>
    </div>
  )
}
