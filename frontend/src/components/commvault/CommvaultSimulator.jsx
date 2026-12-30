import { useEffect, useRef, useState } from 'react'
import { commvaultApi } from '../../api/commvault'
import LabChromeBar from '../lab/LabChromeBar'
import {
  LogIn, Play, RotateCcw, HardDrive, Users, Briefcase, Server, AlertTriangle,
  Database, Shield, Plus, Terminal, CheckCircle2, XCircle, Clock, Loader2,
  Boxes, FileText, Lock, Layers,
} from 'lucide-react'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { simPanelRoot } from '../../utils/simLayout'
import { SimSidebar, SimBreadcrumbs, SimDataTable, SimStatusBadge, SimModal, useSimSession, SimLoginGateCard } from '../sim/shared'
import { renderCommvaultOpsPage, LibraryExtras, ClientNetworkModal } from './CommvaultOpsPages'
import CommvaultVmPage from './CommvaultVmPage'
import CommvaultCloudPage from './CommvaultCloudPage'
import '../../styles/sim-products.css'
import './commvault.css'
import { mouseOnly } from '../../utils/a11y'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

/* SIMULATED-CREDENTIAL: lab-console flavour, not a real secret. Shown to the
   learner on screen (with an autofill button) so the fake console feels real, and
   the gate is bypassed entirely once a provisioned lab session exists. Grants no
   access to anything. Secret scanners should allowlist this marker rather than
   flagging these lines. See docs/AUDIT_2026_08_TODO.md §Y2e. */
const CV_LAB_USER = 'lab_commvault'
const CV_LAB_PASS = 'lab_commvault@123'

const SIDEBAR = [
  { key: 'dashboard', label: 'Dashboard', icon: Layers },
  {
    key: 'protect', label: 'Protect', items: [
      { key: 'clients', label: 'Client Computers', icon: Server },
      { key: 'vms', label: 'Virtual Machines', icon: Layers },
      { key: 'databases', label: 'Databases', icon: Database },
      { key: 'cloud', label: 'Cloud', icon: Boxes },
      { key: 'plans', label: 'Plans', icon: FileText },
      { key: 'schedules', label: 'Schedules', icon: Clock },
    ],
  },
  { key: 'job-controller', label: 'Job Controller', icon: Briefcase },
  {
    key: 'storage', label: 'Storage', items: [
      { key: 'storage-policies', label: 'Storage Policies', icon: Shield },
      { key: 'libraries', label: 'Libraries', icon: HardDrive },
      { key: 'ddb', label: 'Deduplication', icon: Database },
      { key: 'media-agents', label: 'Media Agents', icon: Server },
      { key: 'aux-copies', label: 'Aux Copies', icon: Database },
    ],
  },
  {
    key: 'monitoring', label: 'Monitoring', items: [
      { key: 'alerts', label: 'Alerts', icon: AlertTriangle },
      { key: 'activity', label: 'Activity Log', icon: Users },
      { key: 'sla', label: 'SLA report', icon: FileText },
    ],
  },
  {
    key: 'manage', label: 'Manage', items: [
      { key: 'op-windows', label: 'Operation windows', icon: Clock },
      { key: 'activity-control', label: 'Activity control', icon: Lock },
      { key: 'aging', label: 'Data aging', icon: Database },
      { key: 'throttle', label: 'Network throttling', icon: Boxes },
      { key: 'security', label: 'Security', icon: Shield },
      { key: 'dr', label: 'CommServe DR', icon: Lock },
    ],
  },
]
const NAV_ITEMS = SIDEBAR.flatMap((s) => (s.items ? s.items : [s]))

const JOB_ICON = {
  pending: <Clock size={13} className="text-amber-500" />,
  waiting: <Clock size={13} className="text-orange-500" />,
  running: <Loader2 size={13} className="text-sky-500 animate-spin" />,
  completed: <CheckCircle2 size={13} className="text-emerald-500" />,
  failed: <XCircle size={13} className="text-red-500" />,
  killed: <XCircle size={13} className="text-slate-400" />,
}

function JobProgress({ job }) {
  if (job.status === 'pending') return <span className="text-[11px] text-amber-600">Queued…</span>
  if (job.status === 'waiting') {
    return <span className="text-[11px] text-orange-600" data-testid={`job-wait-${job.id}`}>{job.wait_reason || 'Waiting for resources'}</span>
  }
  if (job.status === 'failed') {
    return (
      <span className="flex flex-col">
        <SimStatusBadge status="failed" />
        {job.fail_reason && <span className="text-[11px] text-red-600" data-testid={`job-fail-${job.id}`}>{job.fail_reason}</span>}
      </span>
    )
  }
  if (job.status === 'completed' || job.status === 'killed') {
    return <SimStatusBadge status={job.status} />
  }
  return (
    <div className="w-32">
      <div className="h-1.5 rounded bg-slate-200 overflow-hidden">
        <div className="h-full rounded bg-sky-500 transition-all duration-500" style={{ width: `${job.progress || 0}%` }} />
      </div>
      <div className="text-[10px] text-slate-500 mt-0.5">{job.progress || 0}%</div>
    </div>
  )
}

export default function CommvaultSimulator({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false, vmwareHref = null,
}) {
  const slug = scenario?.slug || ''
  const { state, loading, busy, run, refresh } = useSimSession(sessionId, slug, commvaultApi)
  const [nav, setNav] = useState('clients')
  const [netClient, setNetClient] = useState(null)
  const [restoreDest, setRestoreDest] = useState('')
  const [restorePath, setRestorePath] = useState('')
  const [copyModal, setCopyModal] = useState(null)
  const [copyForm, setCopyForm] = useState({ name: 'Annual-Archive', library: 'CloudLib-S3', select: 'monthly_full', retention_days: 365 })
  const [tasksOpen, setTasksOpen] = useState(true)
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')
  const [loginError, setLoginError] = useState('')
  const [backupModal, setBackupModal] = useState(null)
  const [restoreModal, setRestoreModal] = useState(null)
  const [restorePoint, setRestorePoint] = useState('')
  const [restoreCopy, setRestoreCopy] = useState('primary')
  const [subclientModal, setSubclientModal] = useState(false)
  const [scName, setScName] = useState('default')
  const [scPolicy, setScPolicy] = useState('Gold-Retention-30d')
  const [scContent, setScContent] = useState('/data')
  const [clientModal, setClientModal] = useState(false)
  const [subclientClient, setSubclientClient] = useState('')
  const [backupType, setBackupType] = useState('Full')
  const [scheduleDraft, setScheduleDraft] = useState(null)
  const [retentionDraft, setRetentionDraft] = useState({})
  const [clientName, setClientName] = useState('new-client')
  const [clientOs, setClientOs] = useState('Linux')
  const [clientIp, setClientIp] = useState('')

  const st = state?.state || {}
  const loggedIn = st?.session?.logged_in
  const goal = st?.goal || {}
  const broken = st?.broken || {}
  const jobs = st.jobs || []
  const TERMINAL = ['completed', 'failed', 'killed']
  const hasLiveJob = jobs.some((j) => !TERMINAL.includes(j.status))

  const refreshRef = useRef(refresh)
  refreshRef.current = refresh
  useEffect(() => {
    if (!loggedIn || !hasLiveJob) return undefined
    // A 1s poll is a network round-trip + full re-render each tick, so stop it
    // entirely while the tab is hidden instead of burning it in the background.
    // Backup/restore jobs here are long-running, so the resume path MUST refresh
    // immediately before restarting the timer — a job routinely reaches a
    // terminal status while hidden, and only restarting the interval would keep
    // showing a stale "Running" badge. The hasLiveJob guard above still owns the
    // real teardown: once every job is terminal the effect re-runs and returns
    // early, removing the listener along with the timer.
    let t = null
    const stop = () => { if (t) { clearInterval(t); t = null } }
    const start = () => { if (!t) t = setInterval(() => { refreshRef.current?.() }, 1000) }
    const onVis = () => {
      if (document.visibilityState === 'visible') { refreshRef.current?.(); start() } else stop()
    }
    // refreshRef (not refresh) is deliberate: the effect must not re-run — and
    // therefore must not drop the listener — every time refresh is re-created.
    if (document.visibilityState === 'visible') start()
    document.addEventListener('visibilitychange', onVis)
    return () => { stop(); document.removeEventListener('visibilitychange', onVis) }
  }, [loggedIn, hasLiveJob])

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: embedded ? (onToggleTerminal || undefined) : onExit,
    hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : 'Terminal',
    vmwareHref,
  }

  const breadcrumbs = [{ label: st?.summary?.commcell || 'CommCell', onClick: () => setNav('clients') }]
  if (nav !== 'clients') breadcrumbs.push({ label: NAV_ITEMS.find((s) => s.key === nav)?.label || nav })

  if (!loading && state && !loggedIn) {
    const submitLogin = (e) => {
      e.preventDefault()
      if (busy) return
      const u = loginUser.trim().toLowerCase()
      const ok = (u === CV_LAB_USER && loginPass === CV_LAB_PASS) || (u === 'admin' && loginPass === 'admin')
      if (ok) {
        setLoginError('')
        run(() => commvaultApi.login(sessionId), 'Signed in')
      } else {
        setLoginError(`Invalid credentials. Use ${CV_LAB_USER} / ${CV_LAB_PASS} for training labs.`)
      }
    }
    return (
      <div className={simPanelRoot(embedded, 'bg-[#0c1930]')}>
        <LabChromeBar title="Commvault Command Center" subtitle={scenario?.title || slug} accent="#0b3d78" {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-4">
          <SimLoginGateCard title="Sign in to Commvault" onClose={onExit} className="bg-white rounded-lg shadow-2xl w-full max-w-[400px] overflow-hidden">
            <div className="px-6 py-4 text-white font-semibold bg-[#0b3d78] flex items-center gap-2">
              <Database size={18} /> CommCell Console
            </div>
            <form onSubmit={submitLogin} className="p-6 space-y-4">
              <p className="text-sm text-slate-600">Sign in to the Commvault CommCell training instance.</p>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Username</label>
                <input aria-label="Username" value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus autoComplete="username"
                  placeholder={CV_LAB_USER}
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none focus:border-[#0b3d78]" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Password</label>
                <input aria-label="Password" type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)} autoComplete="current-password"
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none focus:border-[#0b3d78]" />
              </div>
              {loginError && (
                <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded px-3 py-2">{loginError}</p>
              )}
              <button type="submit" disabled={busy}
                className="cv-btn-primary w-full py-2 flex items-center justify-center gap-2">
                <LogIn size={16} /> Sign In
              </button>
              <button type="button"
                onClick={() => { setLoginUser(CV_LAB_USER); setLoginPass(CV_LAB_PASS); setLoginError('') }}
                className="w-full py-1.5 text-xs text-slate-600 border border-slate-300 rounded hover:bg-slate-50">
                Use lab credentials (autofill)
              </button>
              <p className="text-[10px] text-slate-500 text-center pt-2 border-t border-slate-100">
                Training credentials: <span className="font-mono text-slate-700">{CV_LAB_USER}</span> / <span className="font-mono text-slate-700">{CV_LAB_PASS}</span>
              </p>
            </form>
          </SimLoginGateCard>
        </div>
      </div>
    )
  }

  const renderContent = () => {
    if (nav === 'cloud') return <CommvaultCloudPage sessionId={sessionId} busy={busy} run={run} />
    if (nav === 'vms') return <CommvaultVmPage st={st} sessionId={sessionId} busy={busy} run={run} />
    const opsPage = renderCommvaultOpsPage({ nav, st, sessionId, busy, run })
    if (opsPage) return opsPage
    if (nav === 'clients') {
      return (
        <div className="space-y-3">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h2 className="text-lg font-semibold">Client Computers</h2>
            <button type="button" className="cv-btn-primary flex items-center gap-1" onClick={() => setClientModal(true)}>
              <Plus size={14} /> Add client
            </button>
          </div>
          {broken.missing_client && (
            <div className="cv-panel text-sm text-amber-800 bg-amber-50 border border-amber-200 px-3 py-2 rounded">
              Objective: register a new client with the CommCell.
            </div>
          )}
          <SimDataTable columns={[
            { key: 'name', label: 'Client', sortable: true },
            { key: 'source', label: 'Discovered via', sortable: true },
            { key: 'os', label: 'OS', sortable: true },
            { key: 'ip', label: 'IP' },
            { key: 'status', label: 'Status', render: (r) => (
              <div><SimStatusBadge status={r.status === 'online' ? 'success' : 'error'} label={r.status} />
                {r.net_reason ? <div className="text-[10px] text-red-600 max-w-[16rem]" data-testid={`net-reason-${r.name}`}>{r.net_reason}</div> : null}
                {st.cvx?.index?.[r.name] && st.cvx.index[r.name] !== 'ok' ? <div className="text-[10px] text-amber-700">index not available</div> : null}</div>) },
            { key: 'backup_health', label: 'Protection', render: (r) => (
              <SimStatusBadge
                status={r.backup_health === 'protected' ? 'success' : r.backup_health === 'overdue' ? 'warning' : 'error'}
                label={r.backup_health}
              />
            ) },
            { key: 'actions', label: 'Actions', render: (r) => (
              <div className="flex gap-1" {...mouseOnly((e) => e.stopPropagation())}>
                <button type="button" className="cv-btn-sm" onClick={() => { setBackupType('Full'); setBackupModal(r.name) }}><Play size={11} /> Backup</button>
                <button type="button" className="cv-btn-sm cv-btn-outline" onClick={() => { setSubclientClient(r.name); setSubclientModal(true) }}>Add subclient</button>
                <button type="button" className="cv-btn-sm cv-btn-outline" onClick={() => { setRestorePoint(''); setRestoreCopy('primary'); setRestoreDest(''); setRestorePath(''); setRestoreModal(r.name) }}><RotateCcw size={11} /> Restore</button>
                {r.status === 'offline' && (
                  <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
                    onClick={() => run(() => commvaultApi.restartClientServices(sessionId, r.name), `Services restarted on ${r.name}`)}>
                    Restart services
                  </button>
                )}
                {st.cvx?.net?.[r.name] && (
                  <button type="button" className="cv-btn-sm cv-btn-outline" onClick={() => setNetClient(r.name)}>Network</button>
                )}
                {st.cvx?.index?.[r.name] && st.cvx.index[r.name] !== 'ok' && (
                  <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
                    onClick={() => run(() => commvaultApi.action(sessionId, 'index_rebuild', { client: r.name }), `Index of ${r.name} rebuilt`)}>
                    Rebuild index
                  </button>
                )}
              </div>
            ) },
          ]} rows={st.clients || []} searchKeys={['name', 'ip', 'os']} />
        </div>
      )
    }
    if (nav === 'storage-policies') {
      return (
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">Storage Policies</h2>
          <SimDataTable columns={[
            { key: 'name', label: 'Storage Policy', sortable: true },
            { key: 'retention_days', label: 'Retention', sortable: true, render: (r) => `${r.retention_days} days` },
            { key: 'library', label: 'Library', sortable: true },
            { key: 'enabled', label: 'State', render: (r) => <SimStatusBadge status={r.enabled ? 'success' : 'disabled'} label={r.enabled ? 'Enabled' : 'Disabled'} /> },
            { key: 'actions', label: 'Actions', render: (r) => (
              <div className="flex gap-1">
                {!r.enabled && (
                  <button type="button" className="cv-btn-sm" onClick={(e) => { e.stopPropagation(); run(() => commvaultApi.enablePolicy(sessionId, r.name), 'Storage policy enabled') }}>
                    Enable
                  </button>
                )}
                <button type="button" className="cv-btn-sm cv-btn-outline" onClick={(e) => {
                  e.stopPropagation()
                  run(() => commvaultApi.setRetention(sessionId, r.name, (r.retention_days || 30) + 30), 'Retention updated')
                }}>
                  +30d retention
                </button>
                <input type="number" min="1" aria-label={`Retention days for ${r.name}`} className="w-20 border rounded px-2 py-1 text-xs"
                  onClick={(e) => e.stopPropagation()} value={retentionDraft[r.name] ?? r.retention_days ?? ''}
                  onChange={(e) => setRetentionDraft((d) => ({ ...d, [r.name]: e.target.value }))} />
                <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy || !(Number(retentionDraft[r.name]) >= 1)}
                  onClick={(e) => {
                    e.stopPropagation()
                    run(() => commvaultApi.setRetention(sessionId, r.name, Number(retentionDraft[r.name])), 'Retention updated')
                  }}>
                  Set retention
                </button>
                <button type="button" className="cv-btn-sm cv-btn-outline" onClick={(e) => { e.stopPropagation(); setCopyModal(r.name) }}>
                  Create copy…
                </button>
              </div>
            ) },
          ]} rows={st.storage_policies || []} searchKeys={['name']} />
        </div>
      )
    }
    if (nav === 'job-controller') {
      return (
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">Job Controller</h2>
          <SimDataTable columns={[
            { key: 'id', label: 'Job ID', sortable: true },
            { key: 'kind', label: 'Type', sortable: true, render: (r) => <span className="capitalize">{r.kind}</span> },
            { key: 'subclient', label: 'Subclient', sortable: true },
            { key: 'type', label: 'Job Type', sortable: true },
            { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
            { key: 'status', label: 'Status', render: (r) => <div className="flex items-center gap-1.5">{JOB_ICON[r.status]}<JobProgress job={r} /></div> },
            { key: 'actions', label: 'Actions', render: (r) => !['completed', 'failed', 'killed'].includes(r.status) && (
              <button type="button" className="cv-btn-sm cv-btn-outline" onClick={(e) => {
                e.stopPropagation()
                run(() => commvaultApi.killJob(sessionId, r.id), 'Job killed')
              }}>Kill</button>
            ) },
          ]} rows={jobs} searchKeys={['subclient', 'kind']} emptyMessage="No jobs run yet — start a backup or restore from Client Computers." />
        </div>
      )
    }
    if (nav === 'schedules') {
      return (
        <div className="space-y-3">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h2 className="text-lg font-semibold">Schedules</h2>
            <button type="button" className="cv-btn-primary flex items-center gap-1" disabled={busy || !(st.clients || []).length}
              onClick={() => setScheduleDraft({ name: '', client: st.clients[0].name, type: 'Incremental', cron: '0 2 * * *' })}>
              <Plus size={14} /> Create schedule
            </button>
          </div>
          <SimDataTable columns={[
            { key: 'name', label: 'Schedule', sortable: true },
            { key: 'client', label: 'Client', sortable: true },
            { key: 'type', label: 'Type', sortable: true },
            { key: 'cron', label: 'Cron', sortable: true },
            { key: 'enabled', label: 'State', render: (r) => <SimStatusBadge status={r.enabled ? 'success' : 'disabled'} label={r.enabled ? 'Enabled' : 'Disabled'} /> },
            { key: 'actions', label: 'Actions', render: (r) => !r.enabled && (
              <button type="button" className="cv-btn-sm" onClick={(e) => {
                e.stopPropagation()
                run(() => commvaultApi.enableSchedule(sessionId, r.name), 'Schedule enabled')
              }}>Enable</button>
            ) },
          ]} rows={st.schedules || []} searchKeys={['name', 'client']} />
        </div>
      )
    }
    if (nav === 'aux-copies') {
      return (
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">Auxiliary Copies</h2>
          <SimDataTable columns={[
            { key: 'name', label: 'Copy', sortable: true },
            { key: 'source_policy', label: 'Source policy', sortable: true },
            { key: 'dest_library', label: 'Destination', sortable: true },
            { key: 'rule', label: 'Selection', render: (r) => (r.select ? `${r.select.replace('_', ' ')}, keep ${r.retention_days} d` : 'all jobs') },
            { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'running' ? 'info' : 'success'} label={r.status} /> },
            { key: 'actions', label: 'Actions', render: (r) => (
              <button type="button" className="cv-btn-sm" onClick={(e) => {
                e.stopPropagation()
                run(() => commvaultApi.runAuxCopy(sessionId, r.name), 'Aux copy started')
              }}><Play size={11} /> Run</button>
            ) },
          ]} rows={st.aux_copies || []} searchKeys={['name']} />
        </div>
      )
    }
    if (nav === 'libraries') {
      return (
        <div className="space-y-3">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h2 className="text-lg font-semibold">Disk Libraries</h2>
            <button type="button" className="cv-btn-primary flex items-center gap-1" disabled={busy}
              onClick={() => run(() => commvaultApi.createLibrary(sessionId, `Lib-${Date.now().toString(36).slice(-4)}`), 'Library created')}>
              <Plus size={14} /> Create Library
            </button>
          </div>
          {(st.libraries || []).map((l) => {
            const pct = Math.round(((l.used_gb || 0) / (l.capacity_gb || 1)) * 100)
            return (
              <div key={l.name} className="cv-panel p-4">
                <div className="flex justify-between items-center mb-2">
                  <div className="font-medium flex items-center gap-2"><HardDrive size={15} className="text-[#0b3d78]" /> {l.name}</div>
                  <span className="text-xs text-slate-500">{l.type} · {l.media_agent || '—'} · {l.used_gb} / {l.capacity_gb} GB{l.reserve_gb ? ` · reserve ${l.reserve_gb} GB` : ''}</span>
                </div>
                <div className="h-2 rounded bg-slate-200 overflow-hidden">
                  <div className="h-full rounded" style={{ width: `${pct}%`, background: pct > 85 ? '#ef4444' : '#0b3d78' }} />
                </div>
                {l.type === 'Disk' && (
                  <button type="button" className="cv-btn-sm cv-btn-outline mt-2" disabled={busy}
                    onClick={() => run(() => commvaultApi.expandLibrary(sessionId, l.name, 500), `Mount path added to ${l.name}`)}>
                    Add mount path (+500 GB)
                  </button>
                )}
                <LibraryExtras lib={l} st={st} sessionId={sessionId} busy={busy} run={run} />
              </div>
            )
          })}
        </div>
      )
    }
    if (nav === 'activity') {
      return (
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">Activity Log</h2>
          <SimDataTable columns={[
            { key: 'time', label: 'Time', sortable: true },
            { key: 'severity', label: 'Severity', sortable: true },
            { key: 'message', label: 'Message', sortable: true },
          ]} rows={st.activity_log || st.events || []} searchKeys={['message']} emptyMessage="No activity yet." />
        </div>
      )
    }
    return null
  }

  return (
    <div className={simPanelRoot(embedded, 'cv-shell sim-product')}>
      <LabChromeBar title="CommCell Console" subtitle={scenario?.title || slug}
        accent="#0b3d78" className="lab-chrome-bar !bg-[#0b3d78]" {...chromeProps}>
        <DirectoryAccountSignIn console="commvault" sessionId={sessionId} />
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

      <div className="px-4 py-2 bg-[#081f3d] border-b border-black/20 flex items-center justify-between">
        <SimBreadcrumbs items={breadcrumbs} className="!text-slate-300" />
        <span className="text-xs text-slate-400 flex items-center gap-2">
          {st.cvx?.clock && (
            <span className="flex items-center gap-1" data-testid="cv-clock">
              <Clock size={12} /> CommServe time {String(st.cvx.clock.hour).padStart(2, '0')}:00
              {[1, 8, 24].map((h) => (
                <button key={h} type="button" disabled={busy} className="cv-btn-sm cv-btn-outline !text-slate-200 !border-slate-500"
                  aria-label={`Advance simulated time ${h} hours`}
                  onClick={() => run(() => commvaultApi.action(sessionId, 'advance_time', { hours: h }), `Advanced ${h} h`)}>+{h}h</button>
              ))}
            </span>
          )}
          <Users size={12} /> {st?.session?.user || 'admin'}
        </span>
      </div>

      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={SIDEBAR.filter((s) => s.key !== 'vms' || (st.vmware_vms || []).length > 0)} activeKey={nav} onSelect={setNav} accent="#0b3d78"
          className="!w-[220px] !bg-[#0c1930] cv-sidebar" />
        <main className="flex-1 overflow-auto p-5 bg-[#f4f6fa]">{renderContent()}</main>
        {st.lab && tasksOpen && (
          <SimLabTasksPanel lab={st.lab} title={goal.title} onCollapse={() => setTasksOpen(false)} testPrefix="cv"
            accent="#0b3d78" border="#d0dbea" ink="#0b1d33" />
        )}
      </div>

      <SimModal shellClass="cv-shell" open={!!backupModal} onClose={() => setBackupModal(null)} title={`Run Backup — ${backupModal || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setBackupModal(null)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={() => {
            run(() => commvaultApi.runBackup(sessionId, backupModal, backupType), 'Backup job started')
            setBackupModal(null)
          }}>Run {backupType} Backup</button>
        </>}>
        <label className="block text-sm">Backup type
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={backupType} onChange={(e) => setBackupType(e.target.value)}>
            <option>Full</option>
            <option>Incremental</option>
          </select>
        </label>
        <p className="text-sm text-slate-600 mt-2">Runs a {backupType} backup job against the default subclient of <strong>{backupModal}</strong> using its assigned storage policy.</p>
      </SimModal>

      <SimModal shellClass="cv-shell" open={!!scheduleDraft} onClose={() => setScheduleDraft(null)} title="Create Schedule"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setScheduleDraft(null)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy || !scheduleDraft?.name.trim() || !scheduleDraft?.cron.trim()} onClick={() => {
            run(() => commvaultApi.createSchedule(sessionId, { ...scheduleDraft, name: scheduleDraft.name.trim(), cron: scheduleDraft.cron.trim() }), 'Schedule created')
            setScheduleDraft(null)
          }}>Save schedule</button>
        </>}>
        {scheduleDraft && (
          <div className="space-y-2">
            {[['name', 'Schedule name'], ['client', 'Client'], ['type', 'Backup type'], ['cron', 'Cron expression']].map(([key, label]) => {
              const options = key === 'client' ? (st.clients || []).map((c) => c.name) : key === 'type' ? ['Full', 'Incremental'] : null
              const props = {
                className: 'w-full mt-1 border rounded px-2 py-1.5', value: scheduleDraft[key],
                onChange: (e) => setScheduleDraft((d) => ({ ...d, [key]: e.target.value })),
              }
              return (
                <label key={key} className="block text-sm">{label}
                  {options ? <select {...props}>{options.map((o) => <option key={o}>{o}</option>)}</select> : <input {...props} />}
                </label>
              )
            })}
          </div>
        )}
      </SimModal>

      <SimModal shellClass="cv-shell" open={!!restoreModal} onClose={() => setRestoreModal(null)} title={`Run Restore — ${restoreModal || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setRestoreModal(null)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={() => {
            const opts = { copy: restoreCopy }
            if (restorePoint) opts.recovery_point = restorePoint
            if (restoreDest) opts.dest_client = restoreDest
            if (restorePath) opts.dest_path = restorePath
            run(() => commvaultApi.runRestore(sessionId, restoreModal, opts), 'Restore job started')
            setRestoreModal(null)
          }}>{restorePoint ? 'Restore Selected Point' : 'Restore Latest Backup'}</button>
        </>}>
        {(() => {
          const points = (st.recovery_points || []).filter((p) => p.client === restoreModal)
          const copies = Array.from(new Set(['primary', ...points.flatMap((p) => p.copies || [])]))
          return (
            <>
              <p className="text-sm text-slate-600">Restores <strong>{restoreModal}</strong> in place and verifies the restored files against the recovery point.</p>
              <label className="block text-sm mt-3">Copy to read from
                <select className="w-full mt-1 border rounded px-2 py-1.5" value={restoreCopy} onChange={(e) => setRestoreCopy(e.target.value)}>
                  {copies.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </label>
              <label className="block text-sm mt-3">Recovery point
                <select className="w-full mt-1 border rounded px-2 py-1.5" value={restorePoint} onChange={(e) => setRestorePoint(e.target.value)}>
                  <option value="">Latest available</option>
                  {points.map((p) => (
                    <option key={p.id} value={p.id}>{`${p.id} · ${p.created} · ${p.type} · ${(p.copies || ['primary']).join(', ')}`}</option>
                  ))}
                </select>
              </label>
              <label className="block text-sm mt-3">Destination client (leave empty to restore in place)
                <select className="w-full mt-1 border rounded px-2 py-1.5" value={restoreDest} onChange={(e) => setRestoreDest(e.target.value)} aria-label="Destination client">
                  <option value="">In place ({restoreModal})</option>
                  {(st.clients || []).filter((c) => c.name !== restoreModal).map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}
                </select>
              </label>
              <label className="block text-sm mt-3">Destination path
                <input className="w-full mt-1 border rounded px-2 py-1.5 font-mono" value={restorePath} onChange={(e) => setRestorePath(e.target.value)} placeholder="/restore/data" aria-label="Destination path" />
              </label>
            </>
          )
        })()}
      </SimModal>

      <SimModal shellClass="cv-shell" open={clientModal} onClose={() => setClientModal(false)} title="Add Client"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setClientModal(false)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={() => {
            run(() => commvaultApi.addClient(sessionId, clientName, clientOs, clientIp), 'Client added')
            setClientModal(false)
          }}>Add</button>
        </>}>
        <label className="block text-sm">Client name
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={clientName} onChange={(e) => setClientName(e.target.value)} />
        </label>
        <label className="block text-sm mt-3">Operating system
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={clientOs} onChange={(e) => setClientOs(e.target.value)}>
            <option>Linux</option><option>Windows</option>
          </select>
        </label>
        <label className="block text-sm mt-3">IP address
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={clientIp} onChange={(e) => setClientIp(e.target.value)} placeholder="10.0.0.20" />
        </label>
      </SimModal>

      <SimModal shellClass="cv-shell" open={subclientModal} onClose={() => setSubclientModal(false)} title="Create Subclient"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setSubclientModal(false)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={() => {
            run(() => commvaultApi.createSubclient(sessionId, subclientClient, scName, scPolicy, [scContent]), 'Subclient created')
            setSubclientModal(false)
          }}>Create</button>
        </>}>
        <label className="block text-sm">Subclient name
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={scName} onChange={(e) => setScName(e.target.value)} />
        </label>
        <label className="block text-sm mt-3">Storage policy
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={scPolicy} onChange={(e) => setScPolicy(e.target.value)}>
            {(st.storage_policies || []).map((p) => <option key={p.id} value={p.name}>{p.name}</option>)}
          </select>
        </label>
        <label className="block text-sm mt-3">Content path
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={scContent} onChange={(e) => setScContent(e.target.value)} />
        </label>
      </SimModal>

      <ClientNetworkModal client={netClient} st={st} sessionId={sessionId} busy={busy} run={run} onClose={() => setNetClient(null)} />

      <SimModal shellClass="cv-shell" open={!!copyModal} onClose={() => setCopyModal(null)} title={`Create copy on ${copyModal || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCopyModal(null)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={() => {
            run(() => commvaultApi.action(sessionId, 'copy_create', { policy: copyModal, ...copyForm, retention_days: Number(copyForm.retention_days) }), 'Copy created')
            setCopyModal(null)
          }}>Create copy</button>
        </>}>
        <label className="block text-sm">Copy name
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={copyForm.name} onChange={(e) => setCopyForm({ ...copyForm, name: e.target.value })} aria-label="Copy name" /></label>
        <label className="block text-sm mt-3">Destination library
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={copyForm.library} onChange={(e) => setCopyForm({ ...copyForm, library: e.target.value })} aria-label="Destination library">
            {(st.libraries || []).map((l) => <option key={l.name}>{l.name}</option>)}</select></label>
        <label className="block text-sm mt-3">Jobs to copy
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={copyForm.select} onChange={(e) => setCopyForm({ ...copyForm, select: e.target.value })} aria-label="Jobs to copy">
            <option value="all">every job (synchronous copy)</option><option value="weekly_full">weekly full backups</option><option value="monthly_full">first full of each month</option></select></label>
        <label className="block text-sm mt-3">Retention (days)
          <input type="number" className="w-full mt-1 border rounded px-2 py-1.5" value={copyForm.retention_days} onChange={(e) => setCopyForm({ ...copyForm, retention_days: e.target.value })} aria-label="Copy retention days" /></label>
      </SimModal>

      {broken.missing_subclient && nav === 'clients' && (
        <button type="button" onClick={() => { setSubclientClient(broken.missing_subclient); setSubclientModal(true) }}
          className="fixed bottom-4 right-4 cv-btn-primary shadow-lg">
          <Plus size={14} className="inline mr-1" /> Create missing subclient
        </button>
      )}
    </div>
  )
}
