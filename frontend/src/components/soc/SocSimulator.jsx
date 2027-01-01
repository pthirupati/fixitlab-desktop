import { useMemo, useState } from 'react'
import { socApi } from '../../api/soc'
import LabChromeBar from '../lab/LabChromeBar'
import {
  LogIn, ShieldAlert, Siren, Search, ListChecks, Server, AlertTriangle,
  Terminal, CheckCircle2, ArrowUpCircle, Ban, Lock, Radio,
  KeyRound, Bug, BrickWall, Activity, Scale, UserX, Mail, Gauge, FileText,
} from 'lucide-react'
import { simPanelRoot } from '../../utils/simLayout'
import {
  SimSidebar, SimBreadcrumbs, SimDataTable, SimStatusBadge, useSimSession,
  GlobalSearch, indexSocState, SimLoginGateCard } from '../sim/shared'
import { RuleTuning, LogSources } from './SocEngPages'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { renderSocV2Page } from './SocV2Panels'
import { ReportTable, isReport, renderSocSurfacePage } from './SocSurfaces'
import { AlertWorkPanel, CasesPanel, EvidenceTray, PlaybookRunner, renderSocCaseworkPage } from './SocCasework'
import '../../styles/sim-products.css'
import './soc.css'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

/* SIMULATED-CREDENTIAL: lab-console flavour, not a real secret. Shown to the
   learner on screen (with an autofill button) so the fake console feels real, and
   the gate is bypassed entirely once a provisioned lab session exists. Grants no
   access to anything. Secret scanners should allowlist this marker rather than
   flagging these lines. See docs/AUDIT_2026_08_TODO.md §Y2e. */
const SOC_LAB_USER = 'lab_soc'
const SOC_LAB_PASS = 'lab_soc@123'
const ACCENT = '#ef4444'

const SIDEBAR = [
  { key: 'alerts', label: 'Alerts', icon: Siren },
  { key: 'overview', label: 'Overview', icon: Gauge },
  { key: 'correlation', label: 'Correlation', icon: ListChecks },
  { key: 'ueba', label: 'UEBA', icon: UserX },
  { key: 'incidents', label: 'Incidents', icon: ShieldAlert },
  { key: 'log-search', label: 'Log Search', icon: Search },
  { key: 'playbooks', label: 'Playbooks', icon: ListChecks },
  { key: 'threat-intel', label: 'Threat Intel', icon: Radio },
  { key: 'rules', label: 'Detection Rules', icon: ListChecks },
  { key: 'log-sources', label: 'Log sources', icon: Radio },
  { key: 'assets', label: 'Assets', icon: Server },
  { key: 'containment', label: 'Containment', icon: Lock },
  { key: 'identity', label: 'Identity', icon: UserX },
  { key: 'mail', label: 'Mail gateway', icon: Mail },
  { key: 'services', label: 'Service impact', icon: Gauge },
  { key: 'policy', label: 'Policy', icon: FileText },
  { key: 'pam', label: 'PAM Sessions', icon: KeyRound },
  { key: 'vulns', label: 'Vulnerabilities', icon: Bug },
  { key: 'firewall', label: 'Firewall', icon: BrickWall },
  { key: 'ndr', label: 'Network and DNS', icon: Activity },
  { key: 'cspm', label: 'Cloud compliance', icon: Scale },
  { key: 'activity', label: 'Activity', icon: Server },
]

const SEVERITY_ORDER = { critical: 0, high: 1, medium: 2, low: 3 }

function SeverityBadge({ severity }) {
  const cls = {
    critical: 'soc-sev-critical', high: 'soc-sev-high', medium: 'soc-sev-medium', low: 'soc-sev-low',
  }[severity] || 'soc-sev-low'
  return <span className={`soc-sev-badge ${cls}`}>{severity}</span>
}

export default function SocSimulator({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false, vmwareHref = null,
}) {
  const slug = scenario?.slug || ''
  const { state, loading, busy, run } = useSimSession(sessionId, slug, socApi)
  const [nav, setNav] = useState('alerts')
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')
  const [loginError, setLoginError] = useState('')
  const [selectedAlertId, setSelectedAlertId] = useState(null)
  const [query, setQuery] = useState('')
  const [searchResults, setSearchResults] = useState(null)
  const [searchError, setSearchError] = useState('')
  const [tray, setTray] = useState([])
  const [forms, setForms] = useState({})
  const [tasksOpen, setTasksOpen] = useState(true)
  const setForm = (k, v) => setForms((f) => ({ ...f, [k]: v }))
  const toggleTray = (id) => setTray((t) => (t.includes(id) ? t.filter((x) => x !== id) : [...t, id]))

  const st = state?.state || {}
  const loggedIn = st?.session?.logged_in
  const goal = st?.goal || {}
  const broken = st?.broken || {}
  const alerts = [...(st.alerts || [])].sort((a, b) => (SEVERITY_ORDER[a.severity] ?? 9) - (SEVERITY_ORDER[b.severity] ?? 9))
  const selectedAlert = selectedAlertId ? alerts.find((a) => a.id === selectedAlertId) : null
  const relatedIncident = selectedAlert ? (st.incidents || []).find((i) => i.alert_id === selectedAlert.id) : null
  const searchServices = useMemo(
    () => SIDEBAR.map((s) => ({ key: s.key, label: s.label, keywords: s.key })),
    [],
  )
  const searchResources = useMemo(() => indexSocState(st), [st])

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: embedded ? (onToggleTerminal || undefined) : onExit,
    hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : 'Terminal',
    vmwareHref,
  }

  const breadcrumbs = [{ label: st?.summary?.platform || 'SOC Console', onClick: () => setNav('alerts') }]
  if (nav !== 'alerts') breadcrumbs.push({ label: SIDEBAR.find((s) => s.key === nav)?.label || nav })

  if (!loading && state && !loggedIn) {
    const submitLogin = (e) => {
      e.preventDefault()
      if (busy) return
      const u = loginUser.trim().toLowerCase()
      const ok = (u === SOC_LAB_USER && loginPass === SOC_LAB_PASS) || (u === 'analyst' && loginPass === 'analyst')
      if (ok) {
        setLoginError('')
        run(() => socApi.login(sessionId), 'Signed in')
      } else {
        setLoginError(`Invalid credentials. Use ${SOC_LAB_USER} / ${SOC_LAB_PASS} for training labs.`)
      }
    }
    return (
      <div className={simPanelRoot(embedded, 'bg-[#0a0c12]')}>
        <LabChromeBar title="SOC Console" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-4">
          <SimLoginGateCard title="Sign in to SOC Console" onClose={onExit} className="bg-[#12141c] border border-[#232838] rounded-lg shadow-2xl w-full max-w-[400px] overflow-hidden">
            <div className="px-6 py-4 text-white font-semibold flex items-center gap-2" style={{ background: '#1a1015' }}>
              <ShieldAlert size={18} className="text-red-400" /> FixItLab SIEM
            </div>
            <form onSubmit={submitLogin} className="p-6 space-y-4">
              <p className="text-sm text-slate-400">Sign in to the Security Operations Center console.</p>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Analyst ID</label>
                <input aria-label="Analyst ID" value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus autoComplete="username"
                  placeholder={SOC_LAB_USER}
                  className="w-full border border-slate-700 bg-[#0a0c12] text-slate-100 rounded px-3 py-2 text-sm focus:outline-none focus:border-red-500" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Password</label>
                <input aria-label="Password" type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)} autoComplete="current-password"
                  className="w-full border border-slate-700 bg-[#0a0c12] text-slate-100 rounded px-3 py-2 text-sm focus:outline-none focus:border-red-500" />
              </div>
              {loginError && (
                <p className="text-xs text-red-400 bg-red-950/40 border border-red-800 rounded px-3 py-2">{loginError}</p>
              )}
              <button type="submit" disabled={busy}
                className="soc-btn-primary w-full py-2 flex items-center justify-center gap-2">
                <LogIn size={16} /> Sign In
              </button>
              <button type="button"
                onClick={() => { setLoginUser(SOC_LAB_USER); setLoginPass(SOC_LAB_PASS); setLoginError('') }}
                className="w-full py-1.5 text-xs text-slate-400 border border-slate-700 rounded hover:bg-white/5">
                Use lab credentials (autofill)
              </button>
              <p className="text-[10px] text-slate-500 text-center pt-2 border-t border-slate-800">
                Training credentials: <span className="font-mono text-slate-300">{SOC_LAB_USER}</span> / <span className="font-mono text-slate-300">{SOC_LAB_PASS}</span>
              </p>
            </form>
          </SimLoginGateCard>
        </div>
      </div>
    )
  }

  const renderContent = () => {
    const surface = renderSocSurfacePage({ nav, st, sessionId, busy, run })
    if (surface) return surface
    const v2 = renderSocV2Page({ nav, st, sessionId, busy, run })
    if (v2) return v2
    if (nav === 'log-sources') return <LogSources st={st} sessionId={sessionId} busy={busy} run={run} />
    const cw = renderSocCaseworkPage({ nav, st, sessionId, busy, run, forms, setForm })
    if (cw) return cw
    if (nav === 'alerts') {
      return (
        <div className="soc-split">
          <div className="soc-list-col">
            <h2 className="soc-h">Alert Queue</h2>
            <SimDataTable columns={[
              { key: 'id', label: 'ID', sortable: true },
              { key: 'severity', label: 'Severity', sortable: true, render: (r) => <SeverityBadge severity={r.severity} /> },
              { key: 'title', label: 'Alert', sortable: true },
              { key: 'asset', label: 'Asset', sortable: true },
              { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'new' ? 'warning' : r.status === 'closed' ? 'success' : 'info'} label={r.status} /> },
            ]} rows={alerts} searchKeys={['title', 'asset', 'id']} onRowClick={(r) => setSelectedAlertId(r.id)} />
          </div>
          {selectedAlert && (
            <div className="soc-detail-col">
              <div className="soc-detail-head">
                <SeverityBadge severity={selectedAlert.severity} />
                <span className="soc-detail-title">{selectedAlert.title}</span>
              </div>
              <div className="soc-detail-meta">
                <div><span className="soc-meta-k">Asset</span> {selectedAlert.asset}</div>
                <div><span className="soc-meta-k">Source IP</span> <span className="font-mono">{selectedAlert.source_ip}</span></div>
                <div><span className="soc-meta-k">Status</span> {selectedAlert.status}</div>
              </div>
              {selectedAlert.reporter && <div className="text-[11px] text-slate-400 mb-2">Reported by {selectedAlert.reporter}</div>}
              <div className="soc-action-row">
                {!selectedAlert.acknowledged && (
                  <button type="button" disabled={busy} className="soc-btn-outline"
                    onClick={() => run(() => socApi.acknowledgeAlert(sessionId, selectedAlert.id), 'Alert acknowledged')}>
                    <CheckCircle2 size={13} /> Acknowledge
                  </button>
                )}
                {!relatedIncident && selectedAlert.status !== 'closed' && !st.graded && (
                  <button type="button" disabled={busy} className="soc-btn-outline"
                    onClick={() => run(() => socApi.escalateIncident(sessionId, selectedAlert.id), 'Escalated to incident')}>
                    <ArrowUpCircle size={13} /> Escalate
                  </button>
                )}
                <button type="button" disabled={busy} className="soc-btn-outline"
                  onClick={() => run(() => socApi.enrichAlert(sessionId, selectedAlert.id), 'Alert enriched')}>
                  <Search size={13} /> Enrich IOCs
                </button>
                <button type="button" disabled={busy} className="soc-btn-outline"
                  onClick={() => run(() => socApi.quarantineHost(sessionId, selectedAlert.asset), 'Host quarantined')}>
                  <Lock size={13} /> Quarantine {selectedAlert.asset}
                </button>
                <button type="button" disabled={busy} className="soc-btn-outline"
                  onClick={() => run(() => socApi.blockIp(sessionId, selectedAlert.source_ip), `IP ${selectedAlert.source_ip} blocked`)}>
                  <Ban size={13} /> Block {selectedAlert.source_ip}
                </button>
                {selectedAlert.status !== 'closed' && !st.graded && (
                  <button type="button" disabled={busy} className="soc-btn-danger"
                    onClick={() => run(() => socApi.closeIncident(sessionId, relatedIncident?.id, selectedAlert.id), 'Closed')}>
                    Close
                  </button>
                )}
              </div>
              {st.graded && (
                <AlertWorkPanel alert={selectedAlert} st={st} sessionId={sessionId} busy={busy} run={run} tray={tray} />
              )}
              {selectedAlert.enriched && (selectedAlert.ioc_matches || []).length > 0 && (
                <div className="soc-incident-note">IOC matches: {(selectedAlert.ioc_matches || []).map((i) => i.value).join(', ')}</div>
              )}
              {relatedIncident && (
                <div className="soc-incident-note">Linked incident <strong>{relatedIncident.id}</strong> · {relatedIncident.status}</div>
              )}
            </div>
          )}
        </div>
      )
    }
    if (nav === 'incidents') {
      return (
        <div className="space-y-3">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h2 className="soc-h">Incidents</h2>
            {!st.graded && (
              <button type="button" className="soc-btn-primary" disabled={busy}
                onClick={() => run(() => socApi.createCase(sessionId, `Case-${Date.now().toString(36).slice(-4)}`, (st.alerts || [])[0]?.id), 'Case created')}>
                Create case
              </button>
            )}
          </div>
          <SimDataTable columns={[
            { key: 'id', label: 'Incident', sortable: true },
            { key: 'title', label: 'Title', sortable: true },
            { key: 'asset', label: 'Asset', sortable: true },
            { key: 'severity', label: 'Severity', render: (r) => <SeverityBadge severity={r.severity} /> },
            { key: 'owner', label: 'Owner' },
            { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'closed' ? 'success' : 'warning'} label={r.status} /> },
          ]} rows={st.incidents || []} searchKeys={['title', 'asset']} emptyMessage="No incidents opened yet — escalate an alert." />
          {st.graded && <CasesPanel st={st} sessionId={sessionId} busy={busy} run={run} tray={tray} forms={forms} setForm={setForm} />}
          {!st.graded && (st.cases || []).length > 0 && (
            <>
              <h2 className="soc-h pt-2">Cases</h2>
              <SimDataTable columns={[
                { key: 'id', label: 'Case', sortable: true },
                { key: 'title', label: 'Title', sortable: true },
                { key: 'status', label: 'Status', sortable: true },
                { key: 'created', label: 'Opened', sortable: true },
              ]} rows={st.cases || []} searchKeys={['title']} />
            </>
          )}
        </div>
      )
    }
    if (nav === 'log-search') {
      const submit = async (e) => {
        e.preventDefault()
        const res = await run(() => socApi.searchLogs(sessionId, query))
        setSearchResults(res?.results || [])
        setSearchError(res?.ok === false ? (res.error || 'Search failed') : '')
      }
      return (
        <div className="space-y-3">
          <h2 className="soc-h">Log Search</h2>
          <form onSubmit={submit} className="flex gap-2">
            <input value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Log search query"
              placeholder='e.g. src_ip=198.51.100.23 | stats count by user   (fields: host source user src_ip dst_ip domain event outcome)'
              className="soc-input flex-1" />
            <button type="submit" className="soc-btn-primary" disabled={busy}><Search size={13} /> Search</button>
          </form>
          {searchError && <div className="text-xs text-red-300" role="alert">{searchError}</div>}
          {st.graded && <EvidenceTray tray={tray} onRemove={toggleTray} onClear={() => setTray([])} />}
          {isReport(searchResults) && <ReportTable rows={searchResults} />}
          <div className="soc-log-panel" data-testid="soc-log-panel" hidden={isReport(searchResults)}>
            {(searchResults ?? st.log_index ?? []).length === 0 && <div className="text-xs text-slate-500 p-3">No matching log entries.</div>}
            {(searchResults ?? st.log_index ?? []).map((e, i) => (
              <div key={`${e.time}-${i}`} className="soc-log-row">
                {st.graded && e.id && (
                  <button type="button" className={`soc-btn-outline !py-0 !px-1.5 shrink-0 ${tray.includes(e.id) ? '!border-emerald-500 !text-emerald-300' : ''}`}
                    aria-pressed={tray.includes(e.id)} aria-label={`Evidence ${e.id}`} onClick={() => toggleTray(e.id)}>
                    {tray.includes(e.id) ? '✓' : '+'} {e.id}
                  </button>
                )}
                <span className="soc-log-time">{e.time}</span>
                <span className="soc-log-source">{e.source}</span>
                <span className="soc-log-host">{e.host}</span>
                <span className="soc-log-msg">{e.message}</span>
              </div>
            ))}
          </div>
        </div>
      )
    }
    if (nav === 'playbooks') {
      return (
        <div className="space-y-3">
          <h2 className="soc-h">Response Playbooks</h2>
          {(st.playbooks || []).map((pb) => (
            <div key={pb.id} className="soc-panel p-3">
              <div className="flex justify-between items-center">
                <div className="font-semibold flex items-center gap-2"><ListChecks size={14} /> {pb.name}</div>
                <PlaybookRunner pb={pb} st={st} sessionId={sessionId} busy={busy} run={run} graded={!!st.graded} />
              </div>
              <ol className="mt-2 text-xs text-slate-400 list-decimal list-inside space-y-0.5">
                {(pb.steps || []).map((s) => <li key={s}>{s}</li>)}
              </ol>
            </div>
          ))}
        </div>
      )
    }
    if (nav === 'assets') {
      return (
        <div className="space-y-3">
          <h2 className="soc-h">Monitored Assets</h2>
          <SimDataTable columns={[
            { key: 'name', label: 'Asset', sortable: true },
            { key: 'ip', label: 'IP', sortable: true },
            { key: 'role', label: 'Role' },
            { key: 'criticality', label: 'Criticality', render: (r) => (r.criticality === 'normal' ? <span className="soc-sev-badge soc-sev-low">normal</span> : r.criticality ? <SeverityBadge severity={r.criticality} /> : null) },
            { key: 'data_class', label: 'Data' },
            { key: 'isolation_policy', label: 'Isolation', render: (r) => (r.isolation_policy === 'approval_required' ? 'needs approval' : r.isolation_policy ? 'allowed' : '') },
            { key: 'risk', label: 'Risk', render: (r) => <SeverityBadge severity={r.risk} /> },
            { key: 'quarantined', label: 'Network', render: (r) => <SimStatusBadge status={r.quarantined ? 'error' : 'success'} label={r.quarantined ? 'Quarantined' : 'Connected'} /> },
            { key: 'actions', label: 'Actions', render: (r) => r.quarantined && (
              <button type="button" className="soc-btn-outline" onClick={(e) => {
                e.stopPropagation()
                run(() => socApi.unquarantineHost(sessionId, r.name), 'Host unquarantined')
              }}>Release</button>
            ) },
          ]} rows={st.assets || []} searchKeys={['name', 'ip']} />
          {(st.blocked_ips || []).length > 0 && (
            <div className="soc-panel p-3">
              <div className="font-semibold text-xs uppercase tracking-wide text-slate-400 mb-2 flex items-center gap-1"><Radio size={12} /> Blocked at firewall</div>
              <div className="flex flex-wrap gap-1.5">
                {(st.blocked_ips || []).map((ip) => (
                  <button key={ip} type="button" className="soc-ip-chip font-mono" onClick={() => run(() => socApi.unblockIp(sessionId, ip), `IP ${ip} unblocked`)}>
                    {ip} ×
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )
    }
    if (nav === 'threat-intel') {
      return (
        <div className="space-y-3">
          <div className="flex justify-between items-center">
            <h2 className="soc-h">Indicators of Compromise</h2>
            {!st.graded && (
              <button type="button" className="soc-btn-outline" disabled={busy}
                onClick={() => run(() => socApi.addIoc(sessionId, 'ip', '203.0.113.99', 'scanner'), 'IOC added')}>
                Add sample IOC
              </button>
            )}
          </div>
          <SimDataTable columns={[
            { key: 'type', label: 'Type', sortable: true },
            { key: 'value', label: 'Value', sortable: true },
            { key: 'threat', label: 'Threat', sortable: true },
            { key: 'confidence', label: 'Confidence', sortable: true },
          ]} rows={st.iocs || []} searchKeys={['value', 'threat']} />
        </div>
      )
    }
    if (nav === 'rules') {
      return (
        <div className="space-y-3">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h2 className="soc-h">Detection Rules</h2>
            <button type="button" className="soc-btn-outline" disabled={busy}
              onClick={() => run(() => socApi.createDetectionRule(sessionId, {
                name: `Custom Rule ${Date.now().toString(36).slice(-4)}`,
                severity: 'medium',
              }), 'Rule created')}>
              Create rule
            </button>
          </div>
          <RuleTuning st={st} sessionId={sessionId} busy={busy} run={run} />
          <SimDataTable columns={[
            { key: 'name', label: 'Rule', sortable: true },
            { key: 'severity', label: 'Severity', render: (r) => <SeverityBadge severity={r.severity} /> },
            { key: 'enabled', label: 'State', render: (r) => <SimStatusBadge status={r.enabled ? 'success' : 'disabled'} label={r.enabled ? 'Enabled' : 'Disabled'} /> },
            { key: 'actions', label: 'Actions', render: (r) => (
              <button type="button" className="soc-btn-outline" onClick={(e) => {
                e.stopPropagation()
                run(() => (r.enabled ? socApi.disableRule(sessionId, r.id) : socApi.enableRule(sessionId, r.id)), r.enabled ? 'Rule disabled' : 'Rule enabled')
              }}>{r.enabled ? 'Disable' : 'Enable'}</button>
            ) },
          ]} rows={st.detection_rules || []} searchKeys={['name']} />
        </div>
      )
    }
    if (nav === 'activity') {
      return (
        <div className="space-y-3">
          <h2 className="soc-h">Analyst Activity</h2>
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
    <div className={simPanelRoot(embedded, 'soc-shell sim-product')}>
      <LabChromeBar title="SOC Console" subtitle={scenario?.title || slug}
        accent={ACCENT} className="lab-chrome-bar !bg-[#1a1015]" {...chromeProps}>
        <DirectoryAccountSignIn console="soc" sessionId={sessionId} />
        <GlobalSearch
          services={searchServices}
          resources={searchResources}
          placeholder="Search alerts, assets… (/)"
          onSelect={(hit) => {
            if (hit.navKey) setNav(hit.navKey)
            if (hit.navKey === 'alerts' && hit.id) setSelectedAlertId(hit.id)
          }}
        />
        {st.lab && (
          <button type="button" className="lab-chrome-btn flex items-center gap-1" aria-pressed={tasksOpen} onClick={() => setTasksOpen((o) => !o)}>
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

      <div className="px-4 py-2 bg-[#0e1017] border-b border-black/30 flex items-center justify-between">
        <SimBreadcrumbs items={breadcrumbs} className="!text-slate-400" />
        <span className="text-xs text-slate-500">{st?.session?.user || 'analyst'} · {Object.keys(broken).length > 0 ? `${Object.keys(broken).length} open item(s)` : 'clear'}</span>
      </div>

      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={SIDEBAR} activeKey={nav} onSelect={(k) => { setNav(k); setSelectedAlertId(null) }} accent={ACCENT}
          className="!w-[200px] !bg-[#0e1017] soc-sidebar" />
        <main className="flex-1 overflow-auto p-5 bg-[#0a0c12]">{renderContent()}</main>
        {st.lab && tasksOpen && (
          <SimLabTasksPanel lab={st.lab} title={goal.title} testPrefix="soc" accent="#ef4444" border="#e2e8f0" onCollapse={() => setTasksOpen(false)} />
        )}
      </div>
    </div>
  )
}
