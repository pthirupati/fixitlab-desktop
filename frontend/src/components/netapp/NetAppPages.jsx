import { useState } from 'react'
import { Plus, AlertTriangle, CheckCircle2, XCircle, ArrowUp, ArrowDown, Trash2 } from 'lucide-react'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { netappApi } from '../../api/netapp'

/* ONTAP System Manager-style pages for the simulated cluster. Every control calls an engine
   action; the backend decides the outcome and what the dashboard reports. Layout follows the
   System Manager navigation from general knowledge of ONTAP 9.x — it was not compared against a
   live System Manager, and placement of some pages (e.g. QoS) is approximate. */

const ACCENT = '#0f6d5c'
const PERMISSIONS = ['No Access', 'Read', 'Change', 'Full Control']
const ACCESS_VALUES = ['sys', 'any', 'none', 'never']
const USERS = ['LAB\\alice', 'LAB\\bob', 'LAB\\carol']

function PageHeader({ title, action }) {
  return (
    <div className="flex justify-between items-center flex-wrap gap-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      {action}
    </div>
  )
}

function Tile({ label, value, sub, tone = 'ok' }) {
  const color = tone === 'error' ? '#dc2626' : tone === 'warning' ? '#d97706' : ACCENT
  return (
    <div className="na-panel p-4 min-w-[150px] flex-1">
      <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="text-2xl font-semibold mt-1" style={{ color }}>{value}</div>
      {sub && <div className="text-xs text-slate-500 mt-0.5">{sub}</div>}
    </div>
  )
}

function Bar({ pct, tone }) {
  const color = tone === 'error' ? '#dc2626' : tone === 'warning' ? '#d97706' : ACCENT
  return (
    <div className="h-2 rounded bg-slate-200 overflow-hidden">
      <div className="h-full rounded" style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }} />
    </div>
  )
}

function Field({ label, children }) {
  return <label className="block text-sm mt-3 first:mt-0">{label}{children}</label>
}

const inputCls = 'w-full mt-1 border rounded px-2 py-1.5 text-sm'

function Sparkline({ points, field, color, label, unit }) {
  const w = 300, h = 60
  const vals = points.map((p) => p[field])
  const max = Math.max(...vals, 1), min = Math.min(...vals, 0)
  const x = (i) => (i / Math.max(1, points.length - 1)) * w
  const y = (v) => h - 4 - ((v - min) / Math.max(1e-9, max - min)) * (h - 8)
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[field]).toFixed(1)}`).join(' ')
  return (
    <figure className="m-0">
      <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`${label} over the last 24 samples, now ${vals[vals.length - 1]} ${unit}`} className="w-full h-16" preserveAspectRatio="none">
        <path d={d} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      <figcaption className="text-[11px] text-slate-500">{label}: {vals[vals.length - 1]} {unit} (modelled history)</figcaption>
    </figure>
  )
}

function Dashboard({ st }) {
  const d = st.dashboard || {}
  const perf = d.performance || { volumes: {} }
  const cap = d.capacity || { total_gb: 0, used_gb: 0 }
  const usedPct = cap.total_gb ? Math.round((cap.used_gb / cap.total_gb) * 100) : 0
  const latencyTone = perf.latency_ms >= 5 ? 'error' : perf.latency_ms >= 2 ? 'warning' : 'ok'
  const rows = Object.entries(perf.volumes || {}).map(([name, v]) => ({ id: name, name, ...v }))
  return (
    <div className="space-y-4" data-testid="na-dashboard">
      <PageHeader title="Dashboard" />
      <div className="flex gap-3 flex-wrap">
        <Tile label="Health" value={d.health === 'ok' ? 'Healthy' : d.health === 'warning' ? 'Needs attention' : 'Critical'}
          sub={`${(d.alerts || []).length} active alert(s)`} tone={d.health === 'ok' ? 'ok' : d.health} />
        <Tile label="Capacity" value={`${usedPct}%`} sub={`${cap.used_gb} / ${cap.total_gb} GB used`}
          tone={usedPct >= 90 ? 'warning' : 'ok'} />
        <Tile label="Latency" value={`${perf.latency_ms ?? 0} ms`} sub={`${perf.utilization_pct ?? 0}% of node IOPS budget`} tone={latencyTone} />
        <Tile label="IOPS" value={(perf.cluster_iops ?? 0).toLocaleString()} sub={`${perf.throughput_mbps ?? 0} MB/s`} />
      </div>
      {(st.performance_series || []).length > 1 && (
        <div className="na-panel p-4 grid gap-4 md:grid-cols-2">
          <Sparkline points={st.performance_series} field="iops" color={ACCENT} label="IOPS" unit="IOPS" />
          <Sparkline points={st.performance_series} field="latency_ms" color={perf.latency_ms >= 2 ? '#d97706' : ACCENT} label="Latency" unit="ms" />
        </div>
      )}
      <div className="na-panel p-4">
        <h3 className="font-semibold text-sm mb-2">Health</h3>
        {(d.alerts || []).length === 0 ? (
          <div className="text-sm text-slate-600 flex items-center gap-2"><CheckCircle2 size={14} color={ACCENT} /> No active alerts.</div>
        ) : (
          <ul className="space-y-1.5">
            {d.alerts.map((a, i) => (
              <li key={i} className="text-sm flex items-center gap-2">
                {a.severity === 'error' ? <XCircle size={14} color="#dc2626" /> : <AlertTriangle size={14} color="#d97706" />}
                {a.message}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="na-panel p-4">
        <h3 className="font-semibold text-sm mb-2">Capacity by aggregate</h3>
        <div className="space-y-2">
          {(st.aggregates || []).map((a) => {
            const pct = a.size_gb ? (a.used_gb / a.size_gb) * 100 : 0
            return (
              <div key={a.name}>
                <div className="flex justify-between text-xs text-slate-600"><span>{a.name}</span><span>{a.used_gb} / {a.size_gb} GB ({Math.round(pct)}%)</span></div>
                <Bar pct={pct} tone={pct >= 90 ? 'warning' : 'ok'} />
              </div>
            )
          })}
        </div>
      </div>
      <div className="na-panel p-4">
        <h3 className="font-semibold text-sm mb-2">Performance by volume</h3>
        <SimDataTable columns={[
          { key: 'name', label: 'Volume', sortable: true },
          { key: 'iops', label: 'IOPS', sortable: true, render: (r) => (r.throttled ? `${r.iops} of ${r.demand_iops} (throttled)` : r.iops) },
          { key: 'throughput_mbps', label: 'MB/s', sortable: true },
          { key: 'latency_ms', label: 'Latency (ms)', sortable: true },
          { key: 'qos_policy', label: 'QoS policy', render: (r) => r.qos_policy || '—' },
        ]} rows={rows} searchKeys={['name']} />
        <p className="text-[11px] text-slate-500 mt-2">Modelled workloads: fixed IOPS demand per volume against a {perf.node_iops_budget?.toLocaleString()} IOPS node budget.</p>
      </div>
    </div>
  )
}

function StorageVms({ st, busy, run, sessionId }) {
  const [cifsFor, setCifsFor] = useState(null)
  const [cifsName, setCifsName] = useState('')
  const [domain, setDomain] = useState('lab.local')
  const hasCifs = (svm) => (st.cifs_servers || []).some((c) => c.svm === svm)
  return (
    <div className="space-y-3">
      <PageHeader title="Storage VMs" />
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={r.state === 'running' ? 'success' : 'error'} label={r.state} /> },
        { key: 'protocols', label: 'Protocols', render: (r) => (r.protocols || []).join(', ').toUpperCase() },
        { key: 'cifs', label: 'CIFS server', render: (r) => (st.cifs_servers || []).find((c) => c.svm === r.name)?.name || '—' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            {r.state !== 'running' && (
              <button type="button" className="na-btn-sm" disabled={busy}
                onClick={() => run(() => netappApi.startSvm(sessionId, r.name), 'SVM started')}>Start</button>
            )}
            {!(r.protocols || []).includes('nfs') && (
              <button type="button" className="na-btn-sm" disabled={busy}
                onClick={() => run(() => netappApi.enableProtocol(sessionId, r.name, 'nfs'), 'NFS enabled')}>Enable NFS</button>
            )}
            {!(r.protocols || []).includes('s3') && (
              <button type="button" className="na-btn-sm na-btn-outline" disabled={busy}
                onClick={() => run(() => netappApi.enableProtocol(sessionId, r.name, 's3'), 'S3 enabled')}>Enable S3</button>
            )}
            {!hasCifs(r.name) && (
              <button type="button" className="na-btn-sm na-btn-outline" disabled={busy}
                onClick={() => { setCifsFor(r.name); setCifsName(r.name.toUpperCase().replace(/-/g, '').slice(0, 15)) }}>Set up CIFS</button>
            )}
          </div>
        ) },
      ]} rows={(st.svms || []).map((s) => ({ ...s, id: s.name }))} searchKeys={['name']} />
      <SimModal shellClass="na-shell" open={!!cifsFor} onClose={() => setCifsFor(null)} title={`Set up CIFS server — ${cifsFor || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCifsFor(null)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !cifsName.trim()} onClick={() => {
            run(() => netappApi.createCifsServer(sessionId, cifsFor, cifsName.trim(), domain.trim()), 'CIFS server created')
            setCifsFor(null)
          }}>Create</button>
        </>}>
        <Field label="CIFS server name"><input aria-label="CIFS server name" className={inputCls} value={cifsName} onChange={(e) => setCifsName(e.target.value)} /></Field>
        <Field label="Domain"><input aria-label="Domain" className={inputCls} value={domain} onChange={(e) => setDomain(e.target.value)} /></Field>
      </SimModal>
    </div>
  )
}

function ExportPolicies({ st, busy, run, sessionId }) {
  const policies = st.export_policies || []
  const [sel, setSel] = useState('')
  const [newPolicy, setNewPolicy] = useState(false)
  const [policyName, setPolicyName] = useState('')
  const [ruleModal, setRuleModal] = useState(false)
  const [clients, setClients] = useState('')
  const [ro, setRo] = useState('sys')
  const [rw, setRw] = useState('sys')
  const [su, setSu] = useState('none')
  const [editIdx, setEditIdx] = useState(null)
  const preferred = policies.find((p) => p.name !== 'default' && p.rules.length) || policies[0]
  const current = policies.find((p) => `${p.svm}/${p.name}` === sel) || preferred
  const key = current ? `${current.svm}/${current.name}` : ''
  const usedBy = current ? (st.volumes || []).filter((v) => v.svm === current.svm && (v.policy || 'default') === current.name).map((v) => v.name) : []
  const rules = (current?.rules || []).map((r) => ({ ...r, id: r.index, clients: r.clientmatch.join(', ') }))
  return (
    <div className="space-y-3">
      <PageHeader title="Export policies" action={
        <div className="flex gap-2">
          <button type="button" className="na-btn-primary" onClick={() => setNewPolicy(true)}><Plus size={14} /> New policy</button>
          <button type="button" className="na-btn-primary" disabled={!current} onClick={() => { setEditIdx(null); setClients(''); setRo('sys'); setRw('sys'); setSu('none'); setRuleModal(true) }}><Plus size={14} /> Add rule</button>
        </div>
      } />
      <label className="text-sm block">Policy
        <select aria-label="Export policy" className="border rounded px-2 py-1.5 ml-2 text-sm" value={key} onChange={(e) => setSel(e.target.value)}>
          {policies.map((p) => <option key={`${p.svm}/${p.name}`} value={`${p.svm}/${p.name}`}>{p.svm} / {p.name}</option>)}
        </select>
      </label>
      <p className="text-xs text-slate-600">Rules are evaluated in index order; the first rule whose client match covers the client decides access.
        {usedBy.length > 0 && <> Used by: <strong>{usedBy.join(', ')}</strong>.</>}</p>
      <SimDataTable emptyMessage="This policy has no rules — every client is denied." columns={[
        { key: 'index', label: 'Index', sortable: true },
        { key: 'clients', label: 'Client match' },
        { key: 'ro', label: 'RO rule' },
        { key: 'rw', label: 'RW rule' },
        { key: 'superuser', label: 'Superuser' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            <button type="button" className="na-btn-sm na-btn-outline" aria-label={`Move rule ${r.index} up`} disabled={busy || r.index <= 1}
              onClick={() => run(() => netappApi.reorderExportRule(sessionId, current.svm, current.name, r.index, r.index - 1), 'Rule moved')}><ArrowUp size={11} /></button>
            <button type="button" className="na-btn-sm na-btn-outline" aria-label={`Move rule ${r.index} down`} disabled={busy || r.index >= rules.length}
              onClick={() => run(() => netappApi.reorderExportRule(sessionId, current.svm, current.name, r.index, r.index + 1), 'Rule moved')}><ArrowDown size={11} /></button>
            <button type="button" className="na-btn-sm na-btn-outline" aria-label={`Edit rule ${r.index}`} disabled={busy}
              onClick={() => { setEditIdx(r.index); setClients(r.clientmatch.join(', ')); setRo(r.ro); setRw(r.rw); setSu(r.superuser || 'none'); setRuleModal(true) }}>Edit</button>
            <button type="button" className="na-btn-sm na-btn-outline" aria-label={`Delete rule ${r.index}`} disabled={busy}
              onClick={() => run(() => netappApi.deleteExportRule(sessionId, current.svm, current.name, r.index), 'Rule deleted')}><Trash2 size={11} /></button>
          </div>
        ) },
      ]} rows={rules} />
      <h3 className="font-semibold text-sm pt-2">Volume assignments</h3>
      <SimDataTable columns={[
        { key: 'name', label: 'Volume' },
        { key: 'svm', label: 'SVM' },
        { key: 'policy', label: 'Export policy', render: (v) => (
          <select aria-label={`Policy for ${v.name}`} className="border rounded px-1 py-0.5 text-xs" value={v.policy || 'default'} disabled={busy}
            onChange={(e) => run(() => netappApi.assignExportPolicy(sessionId, v.name, e.target.value), 'Policy assigned')}>
            {policies.filter((p) => p.svm === v.svm).map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
          </select>
        ) },
      ]} rows={(st.volumes || []).map((v) => ({ ...v, id: v.name }))} searchKeys={['name']} />
      <SimModal shellClass="na-shell" open={newPolicy} onClose={() => setNewPolicy(false)} title="New export policy"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setNewPolicy(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !policyName.trim()} onClick={() => {
            run(() => netappApi.createExportPolicy(sessionId, current?.svm || 'svm-prod', policyName.trim()), 'Policy created')
            setNewPolicy(false); setPolicyName('')
          }}>Create</button>
        </>}>
        <Field label="Policy name"><input aria-label="Policy name" className={inputCls} value={policyName} onChange={(e) => setPolicyName(e.target.value)} /></Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={ruleModal} onClose={() => setRuleModal(false)} title={`${editIdx ? `Edit rule ${editIdx}` : 'Add rule'} — ${current?.name || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setRuleModal(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !clients.trim()} onClick={() => {
            const payload = { svm: current.svm, policy: current.name, clientmatch: clients.split(',').map((c) => c.trim()).filter(Boolean), ro, rw, superuser: su }
            run(() => (editIdx ? netappApi.modifyExportRule(sessionId, { ...payload, index: editIdx }) : netappApi.addExportRule(sessionId, payload)), editIdx ? 'Rule updated' : 'Rule added')
            setRuleModal(false); setClients(''); setEditIdx(null)
          }}>{editIdx ? 'Save' : 'Add'}</button>
        </>}>
        <Field label="Client match (comma-separated IPs or CIDRs)">
          <input aria-label="Rule client match" className={`${inputCls} font-mono text-xs`} placeholder="10.0.20.15 or 10.0.20.0/24" value={clients} onChange={(e) => setClients(e.target.value)} />
        </Field>
        <Field label="Read-only access">
          <select aria-label="RO rule" className={inputCls} value={ro} onChange={(e) => setRo(e.target.value)}>{ACCESS_VALUES.map((v) => <option key={v}>{v}</option>)}</select>
        </Field>
        <Field label="Read-write access">
          <select aria-label="RW rule" className={inputCls} value={rw} onChange={(e) => setRw(e.target.value)}>{ACCESS_VALUES.map((v) => <option key={v}>{v}</option>)}</select>
        </Field>
        <Field label="Superuser access (root)">
          <select aria-label="Superuser rule" className={inputCls} value={su} onChange={(e) => setSu(e.target.value)}>{ACCESS_VALUES.map((v) => <option key={v}>{v}</option>)}</select>
        </Field>
      </SimModal>
    </div>
  )
}

function Shares({ st, busy, run, sessionId }) {
  const shares = st.cifs_shares || []
  const [createOpen, setCreateOpen] = useState(false)
  const [name, setName] = useState('')
  const [volume, setVolume] = useState('')
  const [aclFor, setAclFor] = useState(null)
  const [principal, setPrincipal] = useState('')
  const [perm, setPerm] = useState('Change')
  const [testFor, setTestFor] = useState(null)
  const [user, setUser] = useState(USERS[0])
  const [testPerm, setTestPerm] = useState('Change')
  const acl = shares.find((s) => `${s.svm}/${s.name}` === aclFor)
  const lastTests = (st.share_tests || []).slice(0, 5)
  return (
    <div className="space-y-3">
      <PageHeader title="Shares" action={
        <button type="button" className="na-btn-primary" onClick={() => setCreateOpen(true)}><Plus size={14} /> Add share</button>} />
      <SimDataTable columns={[
        { key: 'name', label: 'Share', sortable: true },
        { key: 'svm', label: 'Storage VM', sortable: true },
        { key: 'path', label: 'Path' },
        { key: 'acl', label: 'Access control', render: (r) => (r.acl || []).map((e) => `${e.principal}: ${e.permission}`).join('; ') },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            <button type="button" className="na-btn-sm" onClick={() => setAclFor(`${r.svm}/${r.name}`)}>Edit ACL</button>
            <button type="button" className="na-btn-sm na-btn-outline" onClick={() => setTestFor(r)}>Test access</button>
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy}
              onClick={() => run(() => netappApi.deleteCifsShare(sessionId, r.svm, r.name), 'Share deleted')}>Delete</button>
          </div>
        ) },
      ]} rows={shares.map((s) => ({ ...s, id: `${s.svm}/${s.name}` }))} searchKeys={['name', 'path']} />
      {lastTests.length > 0 && (
        <div className="na-panel p-3">
          <h3 className="font-semibold text-sm mb-1">Recent access tests</h3>
          <ul className="text-xs space-y-1">
            {lastTests.map((t, i) => (
              <li key={i} className="flex items-center gap-2">
                {t.ok ? <CheckCircle2 size={12} color={ACCENT} /> : <XCircle size={12} color="#dc2626" />}{t.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      <SimModal shellClass="na-shell" open={createOpen} onClose={() => setCreateOpen(false)} title="Add share"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCreateOpen(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !name.trim()} onClick={() => {
            const vol = volume || (st.volumes || [])[0]?.name
            run(() => netappApi.createCifsShare(sessionId, (st.volumes || []).find((v) => v.name === vol)?.svm || 'svm-prod', name.trim(), vol), 'Share created')
            setCreateOpen(false); setName('')
          }}>Save</button>
        </>}>
        <Field label="Share name"><input aria-label="Share name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Volume">
          <select aria-label="Share volume" className={inputCls} value={volume || (st.volumes || [])[0]?.name || ''} onChange={(e) => setVolume(e.target.value)}>
            {(st.volumes || []).map((v) => <option key={v.name} value={v.name}>{v.name}</option>)}
          </select>
        </Field>
        <p className="text-[11px] text-slate-500 mt-2">New shares get the default ACL Everyone / Full Control, as in ONTAP.</p>
      </SimModal>
      <SimModal shellClass="na-shell" open={!!acl} onClose={() => setAclFor(null)} title={`Access control — ${acl?.name || ''}`}
        footer={<button type="button" className="na-btn-primary" onClick={() => setAclFor(null)}>Done</button>}>
        <ul className="space-y-1 mb-3">
          {(acl?.acl || []).map((e) => (
            <li key={e.principal} className="flex items-center justify-between text-sm">
              <span>{e.principal} — {e.permission}</span>
              <button type="button" className="na-btn-sm na-btn-outline" aria-label={`Remove ${e.principal}`} disabled={busy}
                onClick={() => run(() => netappApi.setShareAcl(sessionId, acl.svm, acl.name, e.principal, null, true), 'Entry removed')}>Remove</button>
            </li>
          ))}
          {(acl?.acl || []).length === 0 && <li className="text-sm text-slate-500">No entries — nobody can access this share.</li>}
        </ul>
        <Field label="User or group"><input aria-label="User or group" className={inputCls} placeholder="LAB\finance-users" value={principal} onChange={(e) => setPrincipal(e.target.value)} /></Field>
        <Field label="Permission">
          <select aria-label="Permission" className={inputCls} value={perm} onChange={(e) => setPerm(e.target.value)}>{PERMISSIONS.map((p) => <option key={p}>{p}</option>)}</select>
        </Field>
        <button type="button" className="na-btn-primary mt-3" disabled={busy || !principal.trim()}
          onClick={() => { run(() => netappApi.setShareAcl(sessionId, acl.svm, acl.name, principal.trim(), perm), 'ACL updated'); setPrincipal('') }}>Add / update entry</button>
      </SimModal>
      <SimModal shellClass="na-shell" open={!!testFor} onClose={() => setTestFor(null)} title={`Test access — ${testFor?.name || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setTestFor(null)}>Close</button>
          <button type="button" className="na-btn-primary" disabled={busy} onClick={() => {
            run(() => netappApi.testShareAccess(sessionId, testFor.svm, testFor.name, user, testPerm), 'Access granted')
          }}>Run test</button>
        </>}>
        <Field label="Connect as">
          <select aria-label="Test user" className={inputCls} value={user} onChange={(e) => setUser(e.target.value)}>{USERS.map((u) => <option key={u}>{u}</option>)}</select>
        </Field>
        <Field label="Access needed">
          <select aria-label="Access needed" className={inputCls} value={testPerm} onChange={(e) => setTestPerm(e.target.value)}>{PERMISSIONS.slice(1).map((p) => <option key={p}>{p}</option>)}</select>
        </Field>
      </SimModal>
    </div>
  )
}

function Igroups({ st, busy, run, sessionId }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [inits, setInits] = useState('')
  const [addFor, setAddFor] = useState(null)
  const [init, setInit] = useState('')
  return (
    <div className="space-y-3">
      <PageHeader title="SAN initiator groups" action={
        <button type="button" className="na-btn-primary" onClick={() => setOpen(true)}><Plus size={14} /> Add</button>} />
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'svm', label: 'Storage VM' },
        { key: 'protocol', label: 'Protocol' },
        { key: 'os_type', label: 'OS type' },
        { key: 'initiators', label: 'Initiators', render: (r) => (
          <ul className="space-y-0.5">{r.initiators.map((i) => (
            <li key={i} className="font-mono text-[11px] flex items-center gap-1">{i}
              <button type="button" className="text-red-600" aria-label={`Remove ${i} from ${r.name}`} disabled={busy}
                onClick={() => run(() => netappApi.removeInitiator(sessionId, r.name, i), 'Initiator removed')}>×</button></li>))}</ul>
        ) },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            <button type="button" className="na-btn-sm" onClick={() => setAddFor(r.name)}>Add initiator</button>
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy}
              onClick={() => run(() => netappApi.deleteIgroup(sessionId, r.name), 'Initiator group deleted')}>Delete</button>
          </div>
        ) },
      ]} rows={(st.igroups || []).map((g) => ({ ...g, id: g.name }))} searchKeys={['name']} />
      <SimModal shellClass="na-shell" open={open} onClose={() => setOpen(false)} title="Add initiator group"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setOpen(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !name.trim()} onClick={() => {
            run(() => netappApi.createIgroup(sessionId, { svm: 'svm-prod', name: name.trim(), os_type: 'linux', protocol: 'iscsi',
              initiators: inits.split(',').map((i) => i.trim()).filter(Boolean) }), 'Initiator group created')
            setOpen(false); setName(''); setInits('')
          }}>Add</button>
        </>}>
        <Field label="Name"><input aria-label="Igroup name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Initiators (comma-separated IQNs)"><input aria-label="Igroup initiators" className={`${inputCls} font-mono text-xs`} value={inits} onChange={(e) => setInits(e.target.value)} /></Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={!!addFor} onClose={() => setAddFor(null)} title={`Add initiator — ${addFor || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setAddFor(null)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !init.trim()} onClick={() => {
            run(() => netappApi.addInitiator(sessionId, addFor, init.trim()), 'Initiator added'); setAddFor(null); setInit('')
          }}>Add</button>
        </>}>
        <Field label="Initiator IQN"><input aria-label="Initiator IQN" className={`${inputCls} font-mono text-xs`} value={init} onChange={(e) => setInit(e.target.value)} /></Field>
      </SimModal>
    </div>
  )
}

function Qos({ st, busy, run, sessionId }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [iops, setIops] = useState('')
  const volumes = st.volumes || []
  const perf = st.performance?.volumes || {}
  return (
    <div className="space-y-3">
      <PageHeader title="Quality of service" action={
        <button type="button" className="na-btn-primary" onClick={() => setOpen(true)}><Plus size={14} /> Add policy group</button>} />
      <SimDataTable emptyMessage="No QoS policy groups." columns={[
        { key: 'name', label: 'Policy group', sortable: true },
        { key: 'svm', label: 'Storage VM' },
        { key: 'max_iops', label: 'Max IOPS' },
        { key: 'workloads', label: 'Volumes', render: (r) => volumes.filter((v) => v.qos_policy === r.name).map((v) => v.name).join(', ') || '—' },
      ]} rows={(st.qos_policies || []).map((q) => ({ ...q, id: `${q.svm}/${q.name}` }))} searchKeys={['name']} />
      <h3 className="font-semibold text-sm pt-2">Volume assignments</h3>
      <SimDataTable columns={[
        { key: 'name', label: 'Volume', sortable: true },
        { key: 'iops', label: 'IOPS', render: (v) => perf[v.name]?.iops ?? 0 },
        { key: 'latency', label: 'Latency (ms)', render: (v) => perf[v.name]?.latency_ms ?? 0 },
        { key: 'qos', label: 'Policy group', render: (v) => (
          <select aria-label={`QoS for ${v.name}`} className="border rounded px-1 py-0.5 text-xs" value={v.qos_policy || ''} disabled={busy}
            onChange={(e) => run(() => netappApi.assignQos(sessionId, v.name, e.target.value), 'QoS policy assigned')}>
            <option value="">(none)</option>
            {(st.qos_policies || []).filter((q) => q.svm === v.svm).map((q) => <option key={q.name} value={q.name}>{q.name}</option>)}
          </select>
        ) },
      ]} rows={volumes.map((v) => ({ ...v, id: v.name }))} searchKeys={['name']} />
      <SimModal shellClass="na-shell" open={open} onClose={() => setOpen(false)} title="Add policy group"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setOpen(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !name.trim() || !iops} onClick={() => {
            run(() => netappApi.createQosPolicy(sessionId, 'svm-prod', name.trim(), Number(iops)), 'Policy group created')
            setOpen(false); setName(''); setIops('')
          }}>Add</button>
        </>}>
        <Field label="Policy group name"><input aria-label="Policy group name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Maximum throughput (IOPS)"><input aria-label="Maximum IOPS" type="number" className={inputCls} value={iops} onChange={(e) => setIops(e.target.value)} /></Field>
      </SimModal>
    </div>
  )
}

function Security({ st, busy, run, sessionId }) {
  const [tab, setTab] = useState('users')
  const [createOpen, setCreateOpen] = useState(false)
  const [uName, setUName] = useState('')
  const [uRole, setURole] = useState('readonly')
  const me = st.session?.user || 'admin'
  const roleOf = (n) => (st.logins || []).find((l) => l.name === n)?.role
  const arpTone = (s) => (s === 'suspected' ? 'error' : s === 'attack_confirmed' ? 'warning' : 'info')
  return (
    <div className="space-y-3">
      <PageHeader title="Security" action={
        <div className="flex gap-2">
          <button type="button" role="tab" aria-selected={tab === 'users'} className={`na-btn-sm ${tab === 'users' ? '' : 'na-btn-outline'}`} onClick={() => setTab('users')}>Users &amp; roles</button>
          <button type="button" role="tab" aria-selected={tab === 'arp'} className={`na-btn-sm ${tab === 'arp' ? '' : 'na-btn-outline'}`} onClick={() => setTab('arp')}>Anti-ransomware</button>
        </div>} />
      {tab === 'users' && (
        <>
          <div className="na-panel p-3 text-sm flex items-center justify-between flex-wrap gap-2">
            <span data-testid="na-current-user">Signed in as <strong>{me}</strong> (role <strong>{roleOf(me) || st.session?.role || 'admin'}</strong>)</span>
            <button type="button" className="na-btn-primary" onClick={() => setCreateOpen(true)}><Plus size={14} /> Add user</button>
          </div>
          <SimDataTable columns={[
            { key: 'name', label: 'User name', sortable: true },
            { key: 'role', label: 'Role', render: (r) => (
              <select aria-label={`Role for ${r.name}`} className="border rounded px-1 py-0.5 text-xs" value={r.role} disabled={busy}
                onChange={(e) => run(() => netappApi.action(sessionId, 'modify_login', { name: r.name, role: e.target.value }), 'Role updated')}>
                <option>admin</option><option>vsadmin</option><option>readonly</option>
              </select>
            ) },
            { key: 'applications', label: 'Applications' },
            { key: 'locked', label: 'Status', render: (r) => <SimStatusBadge status={r.locked ? 'error' : 'success'} label={r.locked ? 'locked' : 'active'} /> },
            { key: 'actions', label: 'Actions', render: (r) => (
              <div className="flex gap-1 flex-wrap">
                <button type="button" className="na-btn-sm" disabled={busy || r.locked || r.name === me} aria-label={`Sign in as ${r.name}`}
                  title="Lab control: switch the console to this account to see what its role can do"
                  onClick={() => run(() => netappApi.action(sessionId, 'switch_user', { name: r.name }), `Signed in as ${r.name}`)}>Switch user</button>
                <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`${r.locked ? 'Unlock' : 'Lock'} ${r.name}`}
                  onClick={() => run(() => netappApi.action(sessionId, r.locked ? 'unlock_login' : 'lock_login', { name: r.name }), r.locked ? 'Account unlocked' : 'Account locked')}>{r.locked ? 'Unlock' : 'Lock'}</button>
                <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Delete user ${r.name}`}
                  onClick={() => run(() => netappApi.action(sessionId, 'delete_login', { name: r.name }), 'User deleted')}>Delete</button>
              </div>
            ) },
          ]} rows={(st.logins || []).map((l) => ({ ...l, id: l.name }))} searchKeys={['name']} />
          <h3 className="font-semibold text-sm pt-2">Refused commands</h3>
          <SimDataTable emptyMessage="No refused commands." columns={[
            { key: 'time', label: 'Time' }, { key: 'user', label: 'User' }, { key: 'role', label: 'Role' }, { key: 'action', label: 'Command' }, { key: 'message', label: 'Reason' },
          ]} rows={(st.auth_denials || []).map((d, i) => ({ ...d, id: i }))} />
        </>
      )}
      {tab === 'arp' && (
        <>
          <p className="text-xs text-slate-600">Autonomous Ransomware Protection watches for encryption-like write bursts and takes an automatic snapshot when it raises an alert.</p>
          <SimDataTable columns={[
            { key: 'name', label: 'Volume', sortable: true },
            { key: 'arp', label: 'Protection', render: (v) => (
              <select aria-label={`ARP mode for ${v.name}`} className="border rounded px-1 py-0.5 text-xs" value={v.arp || 'disabled'} disabled={busy}
                onChange={(e) => run(() => netappApi.action(sessionId, 'set_arp_mode', { volume: v.name, mode: e.target.value }), 'Protection updated')}>
                <option value="disabled">disabled</option><option value="dry_run">dry-run</option><option value="enabled">enabled</option>
              </select>
            ) },
            { key: 'data_state', label: 'Data', render: (v) => <SimStatusBadge status={v.data_state === 'encrypted' ? 'error' : 'success'} label={v.data_state || 'clean'} /> },
            { key: 'actions', label: 'Actions', render: (v) => (
              <button type="button" className="na-btn-sm na-btn-outline" disabled={busy || v.data_state === 'encrypted'} aria-label={`Simulate attack on ${v.name}`}
                title="Lab control: stands in for ransomware encrypting the volume" onClick={() => run(() => netappApi.action(sessionId, 'inject_ransomware', { volume: v.name }), 'Attack simulated')}>Simulate attack</button>
            ) },
          ]} rows={(st.volumes || []).filter((v) => v.type !== 'dp').map((v) => ({ ...v, id: v.name }))} searchKeys={['name']} />
          <h3 className="font-semibold text-sm pt-2">Alerts</h3>
          <SimDataTable emptyMessage="No anti-ransomware alerts." columns={[
            { key: 'time', label: 'Time' }, { key: 'volume', label: 'Volume' }, { key: 'detail', label: 'Detail' }, { key: 'snapshot', label: 'Automatic snapshot' },
            { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={arpTone(r.state)} label={r.state.replace('_', ' ')} /> },
            { key: 'actions', label: 'Actions', render: (r) => r.state === 'suspected' && (
              <div className="flex gap-1">
                <button type="button" className="na-btn-sm" disabled={busy} aria-label={`Confirm attack on ${r.volume}`}
                  onClick={() => run(() => netappApi.action(sessionId, 'arp_resolve', { volume: r.volume, false_positive: false }), 'Attack confirmed')}>Confirm attack</button>
                <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Mark false positive on ${r.volume}`}
                  onClick={() => run(() => netappApi.action(sessionId, 'arp_resolve', { volume: r.volume, false_positive: true }), 'Marked false positive')}>False positive</button>
              </div>
            ) },
          ]} rows={(st.arp_alerts || []).map((a) => ({ ...a }))} />
        </>
      )}
      <SimModal shellClass="na-shell" open={createOpen} onClose={() => setCreateOpen(false)} title="Add user"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCreateOpen(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !uName.trim()} onClick={() => {
            run(() => netappApi.action(sessionId, 'create_login', { name: uName.trim(), role: uRole }), 'User created'); setCreateOpen(false); setUName('')
          }}>Add</button>
        </>}>
        <Field label="User name"><input aria-label="New user name" className={inputCls} value={uName} onChange={(e) => setUName(e.target.value)} /></Field>
        <Field label="Role">
          <select aria-label="New user role" className={inputCls} value={uRole} onChange={(e) => setURole(e.target.value)}><option>admin</option><option>vsadmin</option><option>readonly</option></select>
        </Field>
      </SimModal>
    </div>
  )
}

function SnapLock({ st, busy, run, sessionId }) {
  const [createOpen, setCreateOpen] = useState(false)
  const [name, setName] = useState('')
  const [type, setType] = useState('enterprise')
  const [minD, setMinD] = useState(1)
  const [maxD, setMaxD] = useState(3650)
  const [defD, setDefD] = useState(30)
  const [commitFor, setCommitFor] = useState(null)
  const [path, setPath] = useState('')
  const [days, setDays] = useState(30)
  const vols = (st.volumes || []).filter((v) => v.snaplock)
  const left = (f) => (f.retention_until_h > (st.sim_hours || 0) ? `${f.retention_until_h - (st.sim_hours || 0)} h left` : 'expired')
  return (
    <div className="space-y-4">
      <PageHeader title="SnapLock" action={<button type="button" className="na-btn-primary" onClick={() => setCreateOpen(true)}><Plus size={14} /> Add SnapLock volume</button>} />
      <p className="text-xs text-slate-600">WORM storage. Retention runs on the modelled clock ({st.sim_hours || 0} h elapsed; advance it under Snapshots). A committed file cannot be deleted until its retention expires; Compliance mode has no override, Enterprise mode allows a privileged delete once enabled on the volume.</p>
      {vols.length === 0 && <div className="na-panel p-4 text-sm text-slate-600">No SnapLock volumes yet.</div>}
      {vols.map((v) => (
        <div key={v.name} className="na-panel p-3 space-y-2" data-testid={`na-snaplock-${v.name}`}>
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="font-semibold text-sm">{v.name} <SimStatusBadge status={v.snaplock.type === 'compliance' ? 'error' : 'warning'} label={v.snaplock.type} />
              <span className="text-xs font-normal text-slate-500 ml-2">retention {v.snaplock.min_days}–{v.snaplock.max_days} days, default {v.snaplock.default_days}</span></h3>
            <div className="flex gap-2">
              <button type="button" className="na-btn-sm" onClick={() => { setCommitFor(v.name); setPath(''); setDays(v.snaplock.default_days) }}>Commit file</button>
              {v.snaplock.type === 'enterprise' && (
                <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`${v.snaplock.privileged_delete === 'enabled' ? 'Disable' : 'Enable'} privileged delete on ${v.name}`}
                  onClick={() => run(() => netappApi.action(sessionId, 'snaplock_modify', { volume: v.name, privileged_delete: v.snaplock.privileged_delete === 'enabled' ? 'disabled' : 'enabled' }), 'Privileged delete changed')}>
                  {v.snaplock.privileged_delete === 'enabled' ? 'Disable' : 'Enable'} privileged delete
                </button>
              )}
            </div>
          </div>
          <SimDataTable emptyMessage="No committed files." columns={[
            { key: 'path', label: 'File' }, { key: 'size_gb', label: 'Size', render: (f) => `${f.size_gb} GB` },
            { key: 'ret', label: 'Retention', render: (f) => left(f) },
            { key: 'actions', label: 'Actions', render: (f) => (
              <div className="flex gap-1">
                <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Delete ${f.path} on ${v.name}`}
                  onClick={() => run(() => netappApi.action(sessionId, 'snaplock_delete', { volume: v.name, path: f.path }), 'File deleted')}>Delete</button>
                {v.snaplock.type === 'enterprise' && (
                  <button type="button" className="na-btn-sm" disabled={busy} aria-label={`Privileged delete ${f.path} on ${v.name}`}
                    onClick={() => run(() => netappApi.action(sessionId, 'snaplock_delete', { volume: v.name, path: f.path, privileged: true }), 'File deleted')}>Privileged delete</button>
                )}
              </div>
            ) },
          ]} rows={(v.worm_files || []).map((f) => ({ ...f, id: f.path }))} />
        </div>
      ))}
      <SimModal shellClass="na-shell" open={createOpen} onClose={() => setCreateOpen(false)} title="Add SnapLock volume"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCreateOpen(false)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !name.trim()} onClick={() => {
            run(() => netappApi.action(sessionId, 'snaplock_create', { name: name.trim(), type, aggregate: 'aggr2', size_gb: 50, min_days: minD, max_days: maxD, default_days: defD }), 'SnapLock volume created')
            setCreateOpen(false); setName('')
          }}>Create</button>
        </>}>
        <Field label="Volume name"><input aria-label="SnapLock volume name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="SnapLock type">
          <select aria-label="SnapLock type" className={inputCls} value={type} onChange={(e) => setType(e.target.value)}><option value="enterprise">enterprise</option><option value="compliance">compliance</option></select>
        </Field>
        <Field label="Minimum retention (days)"><input aria-label="Minimum retention (days)" type="number" className={inputCls} value={minD} onChange={(e) => setMinD(Number(e.target.value))} /></Field>
        <Field label="Maximum retention (days)"><input aria-label="Maximum retention (days)" type="number" className={inputCls} value={maxD} onChange={(e) => setMaxD(Number(e.target.value))} /></Field>
        <Field label="Default retention (days)"><input aria-label="Default retention (days)" type="number" className={inputCls} value={defD} onChange={(e) => setDefD(Number(e.target.value))} /></Field>
        <p className="text-[11px] text-slate-500 mt-2">SnapLock volumes are created as such and cannot be converted later.</p>
      </SimModal>
      <SimModal shellClass="na-shell" open={!!commitFor} onClose={() => setCommitFor(null)} title={`Commit file to WORM — ${commitFor || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCommitFor(null)}>Cancel</button>
          <button type="button" className="na-btn-primary" disabled={busy || !path.trim()} onClick={() => {
            run(() => netappApi.action(sessionId, 'snaplock_commit', { volume: commitFor, path: path.trim(), retention_days: days }), 'File committed'); setCommitFor(null)
          }}>Commit</button>
        </>}>
        <Field label="File path"><input aria-label="WORM file path" className={inputCls} placeholder="contracts/q3.pdf" value={path} onChange={(e) => setPath(e.target.value)} /></Field>
        <Field label="Retention (days)"><input aria-label="Retention (days)" type="number" className={inputCls} value={days} onChange={(e) => setDays(Number(e.target.value))} /></Field>
      </SimModal>
    </div>
  )
}

function AutoSupport({ st, busy, run, sessionId }) {
  const cfg = st.autosupport || { enabled: false, transport: 'smtp', mail_hosts: [], to: [], from: '' }
  const [enabled, setEnabled] = useState(null)
  const [transport, setTransport] = useState(null)
  const [hosts, setHosts] = useState(null)
  const [to, setTo] = useState(null)
  const val = {
    enabled: enabled ?? cfg.enabled, transport: transport ?? cfg.transport,
    hosts: hosts ?? (cfg.mail_hosts || []).join(', '), to: to ?? (cfg.to || []).join(', '),
  }
  const split = (t) => t.split(',').map((x) => x.trim()).filter(Boolean)
  return (
    <div className="space-y-3">
      <PageHeader title="AutoSupport" action={
        <button type="button" className="na-btn-primary" disabled={busy} onClick={() => run(() => netappApi.action(sessionId, 'autosupport_invoke', { type: 'test' }), 'Test message delivered')}>Send test message</button>} />
      <div className="na-panel p-4 space-y-3 max-w-2xl">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" aria-label="AutoSupport enabled" checked={val.enabled} onChange={(e) => setEnabled(e.target.checked)} /> AutoSupport enabled</label>
        <Field label="Transport">
          <select aria-label="AutoSupport transport" className={inputCls} value={val.transport} onChange={(e) => setTransport(e.target.value)}><option value="smtp">smtp</option><option value="https">https</option></select>
        </Field>
        <Field label="Mail hosts (comma-separated)"><input aria-label="Mail hosts" className={inputCls} value={val.hosts} onChange={(e) => setHosts(e.target.value)} /></Field>
        <Field label="Recipients (comma-separated)"><input aria-label="Recipients" className={inputCls} value={val.to} onChange={(e) => setTo(e.target.value)} /></Field>
        <button type="button" className="na-btn-primary" disabled={busy} onClick={() => {
          run(() => netappApi.action(sessionId, 'autosupport_modify', { enabled: val.enabled, transport: val.transport, mail_hosts: split(val.hosts), to: split(val.to) }), 'AutoSupport saved')
          setEnabled(null); setTransport(null); setHosts(null); setTo(null)
        }}>Save</button>
      </div>
      <h3 className="font-semibold text-sm pt-2">Message history</h3>
      <SimDataTable emptyMessage="No messages sent yet." columns={[
        { key: 'id', label: '#' }, { key: 'time', label: 'Time' }, { key: 'type', label: 'Type' }, { key: 'transport', label: 'Transport' },
        { key: 'status', label: 'Status', render: (m) => <SimStatusBadge status={m.status === 'delivered' ? 'success' : 'error'} label={m.status} /> },
        { key: 'detail', label: 'Detail' },
      ]} rows={(st.asup_messages || []).map((m) => ({ ...m }))} />
    </div>
  )
}

/** NetApp's lab task panel (shared implementation, NetApp colours and test ids). */
export function LabTasksPanel(props) {
  return <SimLabTasksPanel testPrefix="na" accent={ACCENT} {...props} />
}

function Events({ st }) {
  return (
    <div className="space-y-3">
      <PageHeader title="Events" />
      <h3 className="font-semibold text-sm">EMS events</h3>
      <SimDataTable columns={[
        { key: 'time', label: 'Time', sortable: true }, { key: 'node', label: 'Node', sortable: true },
        { key: 'severity', label: 'Severity', sortable: true, render: (r) => <SimStatusBadge status={r.severity === 'alert' ? 'error' : r.severity === 'warning' ? 'warning' : 'info'} label={r.severity} /> },
        { key: 'name', label: 'Event', sortable: true }, { key: 'message', label: 'Message' },
      ]} rows={(st.ems || []).map((e, i) => ({ ...e, id: i }))} searchKeys={['name', 'message']} emptyMessage="No EMS events." />
      <h3 className="font-semibold text-sm pt-2">Activity</h3>
      <SimDataTable columns={[
        { key: 'time', label: 'Time', sortable: true },
        { key: 'severity', label: 'Severity', sortable: true, render: (r) => <SimStatusBadge status={r.severity === 'success' ? 'success' : r.severity === 'warning' ? 'warning' : 'info'} label={r.severity} /> },
        { key: 'message', label: 'Message', sortable: true },
      ]} rows={(st.events || []).map((e, i) => ({ ...e, id: i }))} searchKeys={['message']} emptyMessage="No activity yet." />
    </div>
  )
}

function Jobs({ st }) {
  return (
    <div className="space-y-3">
      <PageHeader title="Jobs" />
      <SimDataTable columns={[
        { key: 'id', label: 'Job ID', sortable: true }, { key: 'name', label: 'Description', sortable: true },
        { key: 'node', label: 'Node' }, { key: 'start', label: 'Start time', sortable: true }, { key: 'duration', label: 'Duration' },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status="success" label={r.state} /> },
      ]} rows={st.jobs || []} searchKeys={['name']} emptyMessage="No jobs yet." />
    </div>
  )
}

export function renderNetAppPage({ nav, st, sessionId, busy, run }) {
  const props = { st, sessionId, busy, run }
  switch (nav) {
    case 'dashboard': return <Dashboard st={st} />
    case 'svms': return <StorageVms {...props} />
    case 'exportpolicies': return <ExportPolicies {...props} />
    case 'shares': return <Shares {...props} />
    case 'igroups': return <Igroups {...props} />
    case 'qos': return <Qos {...props} />
    case 'events': return <Events st={st} />
    case 'jobs': return <Jobs st={st} />
    case 'security': return <Security {...props} />
    case 'snaplock': return <SnapLock {...props} />
    case 'autosupport': return <AutoSupport {...props} />
    default: return null
  }
}
