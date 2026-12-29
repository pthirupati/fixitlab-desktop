import { useState } from 'react'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { commvaultApi } from '../../api/commvault'

/* Command Center pages for the CommCell configuration (operation windows, activity control, deduplication, data aging,
   databases, plans/SLA, security, DR, alerts, throttling). Every control calls an engine action; the browser never decides
   an outcome. Graded labs refuse nothing here: these are the same screens a backup administrator uses. */

const act = (sessionId, action, payload) => () => commvaultApi.action(sessionId, action, payload)

function Page({ title, hint, actions, children }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <div>
          <h2 className="text-lg font-semibold">{title}</h2>
          {hint && <p className="text-xs text-slate-500 mt-0.5 max-w-3xl">{hint}</p>}
        </div>
        {actions}
      </div>
      {children}
    </div>
  )
}

function Tile({ label, value, tone }) {
  return (
    <div className="cv-tile">
      <div className="cv-tile-label">{label}</div>
      <div className="cv-tile-num" style={tone ? { color: tone } : undefined}>{value}</div>
    </div>
  )
}

function Bar({ pct, warn = 85 }) {
  const p = Math.max(0, Math.min(100, pct))
  return (
    <div className="h-2 rounded bg-slate-200 overflow-hidden" role="progressbar" aria-valuenow={Math.round(p)} aria-valuemin={0} aria-valuemax={100}>
      <div className="h-full rounded" style={{ width: `${p}%`, background: p >= warn ? '#ef4444' : '#0b3d78' }} />
    </div>
  )
}

function Num({ value, onChange, min = 0, max = 100, label, testId }) {
  return (
    <input type="number" min={min} max={max} value={value} aria-label={label} data-testid={testId}
      onChange={(e) => onChange(e.target.value)} className="w-20 border rounded px-2 py-1 text-sm" />
  )
}

const fmtH = (h) => `${String(h).padStart(2, '0')}:00`

/* ── Dashboard ─────────────────────────────────────────────────────────────── */
function Dashboard({ st }) {
  const jobs = st.jobs || []
  const failed = jobs.filter((j) => j.status === 'failed').length
  const running = jobs.filter((j) => ['pending', 'running', 'waiting'].includes(j.status)).length
  const done = jobs.filter((j) => j.status === 'completed').length
  const sla = st.cvx?.sla || []
  const slaMet = sla.filter((r) => r.status === 'Met').length
  const libs = st.libraries || []
  const alerts = (st.cvx?.alerts?.log || []).slice(0, 5)
  return (
    <Page title="Dashboard" hint="Simulated Command Center view of this lab's CommCell.">
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <Tile label="Jobs completed" value={done} tone="#15803d" />
        <Tile label="Jobs failed" value={failed} tone={failed ? '#b91c1c' : undefined} />
        <Tile label="Running / waiting" value={running} tone={running ? '#b45309' : undefined} />
        <Tile label="SLA met" value={sla.length ? `${slaMet} / ${sla.length}` : 'n/a'} tone={sla.length && slaMet < sla.length ? '#b91c1c' : '#15803d'} />
        <Tile label="CommServe time" value={fmtH(st.cvx?.clock?.hour ?? 0)} />
      </div>
      <div className="cv-panel p-4 space-y-3">
        <h3 className="font-semibold text-sm">Storage</h3>
        {libs.map((l) => (
          <div key={l.name}>
            <div className="flex justify-between text-xs mb-1"><span>{l.name}</span><span>{l.used_gb} / {l.capacity_gb} GB</span></div>
            <Bar pct={((l.used_gb || 0) / (l.capacity_gb || 1)) * 100} />
          </div>
        ))}
      </div>
      <div className="cv-panel p-4">
        <h3 className="font-semibold text-sm mb-2">Recent alerts</h3>
        {alerts.length === 0 ? <p className="text-xs text-slate-500">No alerts have fired.</p> : (
          <ul className="text-xs space-y-1">{alerts.map((a, i) => <li key={i}>{a.time} {a.alert}: job {a.job} to {a.to}, {a.status}</li>)}</ul>
        )}
      </div>
    </Page>
  )
}

/* ── Databases (SQL agent) ─────────────────────────────────────────────────── */
function Databases({ st, sessionId, busy, run }) {
  const rows = st.cvx?.sql || []
  return (
    <Page title="Databases" hint="SQL Server instances protected by the SQL agent. A log backup truncates the transaction log; it needs a full backup as its anchor.">
      <SimDataTable rowKey="db" searchKeys={['db', 'client']} rows={rows} emptyMessage="No database instances are managed in this lab." columns={[
        { key: 'db', label: 'Database' },
        { key: 'client', label: 'Server' },
        { key: 'recovery_model', label: 'Recovery model', render: (r) => (
          <select aria-label={`Recovery model of ${r.db}`} value={r.recovery_model} disabled={busy}
            onChange={(e) => run(act(sessionId, 'sql_recovery_model', { db: r.db, model: e.target.value }), 'Recovery model changed')}
            className="border rounded px-1 py-0.5 text-xs">
            <option>FULL</option><option>BULK_LOGGED</option><option>SIMPLE</option>
          </select>) },
        { key: 'log_used_pct', label: 'Log used', render: (r) => (
          <div className="w-32"><Bar pct={r.log_used_pct || 0} warn={80} /><span className="text-[10px] text-slate-500">{Math.round(r.log_used_pct)}% · {r.log_disk_free_gb} GB free on log disk</span></div>) },
        { key: 'chain_ok', label: 'Log chain', render: (r) => <SimStatusBadge status={r.chain_ok ? 'success' : 'warning'} label={r.chain_ok ? 'anchored' : 'no full backup'} /> },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={String(r.state).startsWith('read-only') ? 'error' : 'success'} label={r.state} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            <button type="button" className="cv-btn-sm" disabled={busy} onClick={() => run(act(sessionId, 'sql_backup', { db: r.db, type: 'full' }), 'Full backup started')}>Full backup</button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => run(act(sessionId, 'sql_backup', { db: r.db, type: 'log' }), 'Log backup started')}>Log backup</button>
          </div>) },
      ]} />
    </Page>
  )
}

/* ── Plans ─────────────────────────────────────────────────────────────────── */
function Plans({ st, sessionId, busy, run }) {
  const plans = st.cvx?.plans || []
  const clients = (st.clients || []).map((c) => c.name)
  const [pick, setPick] = useState({})
  const [rpo, setRpo] = useState({})
  return (
    <Page title="Plans" hint="A server plan sets the RPO the SLA report measures. A server only counts as protected when it is associated with a plan.">
      {plans.map((p) => (
        <div key={p.name} className="cv-panel p-4 space-y-2">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="font-medium">{p.name}</div>
            <span className="text-xs text-slate-500">RPO {p.rpo_hours} h · retention {p.retention_days} d</span>
          </div>
          <div className="text-xs">Servers: {p.subclients.length ? p.subclients.join(', ') : 'none'}</div>
          <div className="flex gap-2 items-center flex-wrap">
            <select aria-label={`Add a server to ${p.name}`} className="border rounded px-2 py-1 text-sm" value={pick[p.name] || ''}
              onChange={(e) => setPick({ ...pick, [p.name]: e.target.value })}>
              <option value="">Select a server…</option>
              {clients.filter((c) => !p.subclients.includes(c)).map((c) => <option key={c}>{c}</option>)}
            </select>
            <button type="button" className="cv-btn-sm" disabled={busy || !pick[p.name]}
              onClick={() => run(act(sessionId, 'plan_assign', { plan: p.name, client: pick[p.name] }), 'Server associated')}>Associate</button>
            <span className="text-xs text-slate-500 ml-3">RPO (h)</span>
            <Num value={rpo[p.name] ?? p.rpo_hours} min={1} max={168} label={`RPO of ${p.name}`} onChange={(v) => setRpo({ ...rpo, [p.name]: v })} />
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
              onClick={() => run(act(sessionId, 'plan_update', { plan: p.name, rpo_hours: rpo[p.name] ?? p.rpo_hours }), 'Plan updated')}>Save RPO</button>
          </div>
        </div>
      ))}
    </Page>
  )
}

/* ── SLA report ────────────────────────────────────────────────────────────── */
function SlaReport({ st }) {
  const rows = st.cvx?.sla || []
  return (
    <Page title="Reports: SLA" hint="Measured against the plan RPO on the CommServe clock. 'Not protected' means no plan is associated.">
      <SimDataTable rowKey="client" searchKeys={['client', 'plan']} rows={rows} emptyMessage="No servers are in the SLA scope of this lab." columns={[
        { key: 'client', label: 'Server' },
        { key: 'plan', label: 'Plan', render: (r) => r.plan || '—' },
        { key: 'rpo_hours', label: 'RPO (h)', render: (r) => r.rpo_hours ?? '—' },
        { key: 'last_backup_h_ago', label: 'Last backup', render: (r) => (r.last_backup_h_ago == null ? 'never' : `${r.last_backup_h_ago} h ago`) },
        { key: 'schedule', label: 'Schedule', render: (r) => (r.schedule ? `${r.schedule} (${r.schedule_enabled ? 'enabled' : 'disabled'})` : 'none') },
        { key: 'status', label: 'SLA', render: (r) => <SimStatusBadge status={r.status === 'Met' ? 'success' : r.status === 'Missed' ? 'warning' : 'error'} label={`${r.status}: ${r.why}`} /> },
      ]} />
    </Page>
  )
}

/* ── Deduplication engines ─────────────────────────────────────────────────── */
function Ddb({ st, sessionId, busy, run }) {
  const [add, setAdd] = useState({})
  const [confirmSeal, setConfirmSeal] = useState(null)
  return (
    <Page title="Deduplication engines" hint="A DDB needs free space on its volume (10% safety threshold), an online MediaAgent and a healthy store. Sealing starts a new store: every client then sends a full baseline.">
      {(st.cvx?.ddbs || []).map((d) => (
        <div key={d.name} className="cv-panel p-4 space-y-2">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <div className="font-medium">{d.name} <span className="text-xs text-slate-500">on {d.ma} · {d.volume} · store generation {d.generation}</span></div>
            <SimStatusBadge status={d.status === 'online' ? 'success' : 'error'} label={d.status} />
          </div>
          <Bar pct={100 - d.free_pct} warn={90} />
          <div className="text-xs text-slate-600">{d.used_gb} / {d.capacity_gb} GB used · {d.free_pct}% free{d.max_gb ? ` · LUN limit ${d.max_gb} GB` : ''}</div>
          <div className="flex gap-2 items-center flex-wrap">
            <span className="text-xs">Extend volume by (GB)</span>
            <Num value={add[d.name] ?? 100} min={1} max={5000} label={`Extend ${d.name} by GB`} onChange={(v) => setAdd({ ...add, [d.name]: v })} />
            <button type="button" className="cv-btn-sm" disabled={busy}
              onClick={() => run(act(sessionId, 'ddb_expand', { name: d.name, add_gb: add[d.name] ?? 100 }), 'Volume extended')}>Extend volume</button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy || d.status === 'online'}
              onClick={() => run(act(sessionId, 'ddb_recover', { name: d.name }), 'Reconstruction started')}>Reconstruct</button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => setConfirmSeal(d.name)}>Seal store…</button>
          </div>
        </div>
      ))}
      <SimModal shellClass="cv-shell" open={!!confirmSeal} onClose={() => setConfirmSeal(null)} title={`Seal ${confirmSeal || ''}?`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setConfirmSeal(null)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={() => { run(act(sessionId, 'ddb_seal', { name: confirmSeal }), 'Store sealed'); setConfirmSeal(null) }}>Seal</button>
        </>}>
        <p className="text-sm text-slate-600">Sealing abandons the existing deduplicated data for new backups. Every client will send a full baseline and the library will grow quickly. Reconstruction is the normal first choice.</p>
      </SimModal>
    </Page>
  )
}

/* ── Media agents ──────────────────────────────────────────────────────────── */
function MediaAgents({ st, sessionId, busy, run }) {
  const ma = st.cvx?.ma || {}
  return (
    <Page title="Media Agents">
      <SimDataTable rowKey="name" searchKeys={['name']} rows={st.media_agents || []} columns={[
        { key: 'name', label: 'Media Agent', sortable: true },
        { key: 'os', label: 'OS' },
        { key: 'streams', label: 'Streams' },
        { key: 'free_space_gb', label: 'Free (GB)' },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'online' ? 'success' : 'error'} label={r.status} /> },
        { key: 'uptime', label: 'Services up', render: (r) => (ma[r.name] ? `${ma[r.name].uptime_h} h (boot ${ma[r.name].boot_epoch})` : '—') },
        { key: 'actions', label: 'Services', render: (r) => (ma[r.name] ? (
          <div className="flex gap-1">
            <button type="button" className="cv-btn-sm" disabled={busy} onClick={() => run(act(sessionId, 'ma_services', { name: r.name, op: 'start' }), 'Services started')}>Start</button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => run(act(sessionId, 'ma_services', { name: r.name, op: 'restart' }), 'Services restarted')}>Restart</button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => run(act(sessionId, 'ma_services', { name: r.name, op: 'stop' }), 'Services stopped')}>Stop</button>
          </div>) : null) },
      ]} />
    </Page>
  )
}

/* ── Library extras (mount paths, data paths, credentials) ─────────────────── */
export function LibraryExtras({ lib, st, sessionId, busy, run }) {
  const x = st.cvx || {}
  const paths = (x.mount_paths || []).filter((m) => m.library === lib.name)
  const lp = (x.library_paths || {})[lib.name]
  const cred = (x.cloud || {})[lib.name]
  const [key, setKey] = useState('')
  const [secret, setSecret] = useState('')
  const [share, setShare] = useState('')
  const mas = (st.media_agents || []).map((m) => m.name)
  return (
    <div className="mt-3 space-y-2 border-t border-slate-100 pt-2" data-testid={`lib-extras-${lib.name}`}>
      {paths.length > 0 && (
        <table className="text-xs w-full"><thead><tr className="text-left text-slate-500"><th>Mount path</th><th>MediaAgent</th><th>Write</th><th /></tr></thead>
          <tbody>{paths.map((m) => (
            <tr key={m.path}>
              <td className="font-mono">{m.path}{m.note ? <span className="block text-[10px] text-slate-500 font-sans">{m.note}</span> : null}</td>
              <td>{m.ma}</td>
              <td><SimStatusBadge status={m.write ? 'success' : 'disabled'} label={m.write ? 'enabled' : 'disabled'} /></td>
              <td><button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
                onClick={() => run(act(sessionId, 'mount_path_write', { library: lib.name, path: m.path, enabled: !m.write }), 'Mount path updated')}>
                {m.write ? 'Disable write' : 'Enable write'}</button></td>
            </tr>))}</tbody></table>
      )}
      {lp && (
        <div className="flex items-center gap-2 flex-wrap text-xs">
          <span>Reachable from: <strong>{lp.accessible_from.join(', ') || 'none'}</strong></span>
          <select aria-label={`Share ${lib.name} with a MediaAgent`} className="border rounded px-1 py-0.5" value={share} onChange={(e) => setShare(e.target.value)}>
            <option value="">Share mount path with…</option>
            {mas.filter((m) => !lp.accessible_from.includes(m)).map((m) => <option key={m}>{m}</option>)}
          </select>
          <button type="button" className="cv-btn-sm" disabled={busy || !share}
            onClick={() => run(act(sessionId, 'library_share_path', { library: lib.name, ma: share }), 'Mount path shared')}>Share mount path</button>
          <label className="flex items-center gap-1 ml-2">
            <input type="checkbox" checked={!!lp.failover} disabled={busy}
              onChange={(e) => run(act(sessionId, 'library_failover', { library: lib.name, enabled: e.target.checked }), 'Failover updated')} />
            Data path failover
          </label>
        </div>
      )}
      {cred && (
        <div className="flex items-center gap-2 flex-wrap text-xs">
          <SimStatusBadge status={cred.valid ? 'success' : 'error'} label={cred.valid ? `credentials valid (${cred.key_id})` : `credentials expired (${cred.key_id})`} />
          <input aria-label="Access key ID" placeholder="Access key ID" value={key} onChange={(e) => setKey(e.target.value)} className="border rounded px-2 py-1 w-44" />
          <input aria-label="Secret" type="password" placeholder="Secret" value={secret} onChange={(e) => setSecret(e.target.value)} className="border rounded px-2 py-1 w-36" />
          <button type="button" className="cv-btn-sm" disabled={busy}
            onClick={() => run(act(sessionId, 'library_credentials', { library: lib.name, key_id: key, secret }), 'Credentials verified')}>Update credentials</button>
        </div>
      )}
    </div>
  )
}

/* ── Data aging ────────────────────────────────────────────────────────────── */
function Aging({ st, sessionId, busy, run }) {
  const a = st.cvx?.aging || {}
  const req = st.cvx?.required_copies || {}
  return (
    <Page title="Data aging" hint="Removes jobs past retention. A job is kept while it is under hold or has not yet been copied to a copy the policy requires."
      actions={<button type="button" className="cv-btn-primary" disabled={busy} onClick={() => run(act(sessionId, 'run_data_aging', {}), 'Data aging finished')}>Run data aging now</button>}>
      <div className="cv-panel p-4 text-sm space-y-1">
        <div>Last run: {a.last_run || 'never'}{a.last_run ? ` · ${a.removed} aged, ${a.freed_gb} GB freed` : ''}</div>
        {Object.keys(req).length > 0 && <div className="text-xs text-slate-600">Required copies: {Object.entries(req).map(([k, v]) => `${k} → ${v.join(', ')}`).join('; ')}</div>}
      </div>
      <div className="cv-panel p-4">
        <h3 className="font-semibold text-sm mb-2">Last run details</h3>
        {(a.log || []).length === 0 ? <p className="text-xs text-slate-500">Nothing to show yet.</p> : (
          <ul className="text-xs font-mono space-y-0.5 max-h-72 overflow-auto">{a.log.map((l, i) => <li key={i}>{l}</li>)}</ul>
        )}
      </div>
    </Page>
  )
}

/* ── Operation windows ─────────────────────────────────────────────────────── */
function OpWindows({ st, sessionId, busy, run }) {
  const [edit, setEdit] = useState({})
  const [nw, setNw] = useState({ name: '', start: 8, end: 18 })
  const hour = st.cvx?.clock?.hour ?? 0
  return (
    <Page title="Operation windows" hint={`A blackout window stops the operation inside its hours. CommServe time is ${fmtH(hour)}.`}>
      <SimDataTable rowKey="id" rows={st.cvx?.op_windows || []} searchKeys={['name']} columns={[
        { key: 'name', label: 'Window' },
        { key: 'scope', label: 'Scope' },
        { key: 'operations', label: 'Blocks', render: (r) => r.operations.join(', ') },
        { key: 'hours', label: 'From → to (hour)', render: (r) => (
          <div className="flex items-center gap-1">
            <Num value={edit[r.id]?.start ?? r.start} max={23} label={`Start hour of ${r.name}`} onChange={(v) => setEdit({ ...edit, [r.id]: { ...edit[r.id], start: v } })} />
            <span>→</span>
            <Num value={edit[r.id]?.end ?? r.end} max={23} label={`End hour of ${r.name}`} onChange={(v) => setEdit({ ...edit, [r.id]: { ...edit[r.id], end: v } })} />
          </div>) },
        { key: 'enabled', label: 'State', render: (r) => <SimStatusBadge status={r.enabled ? 'success' : 'disabled'} label={r.enabled ? 'enabled' : 'disabled'} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            <button type="button" className="cv-btn-sm" disabled={busy}
              onClick={() => run(act(sessionId, 'op_window_update', { id: r.id, start: edit[r.id]?.start ?? r.start, end: edit[r.id]?.end ?? r.end }), 'Window saved')}>Save</button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
              onClick={() => run(act(sessionId, 'op_window_update', { id: r.id, enabled: !r.enabled }), 'Window updated')}>{r.enabled ? 'Disable' : 'Enable'}</button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
              onClick={() => run(act(sessionId, 'op_window_delete', { id: r.id }), 'Window deleted')}>Delete</button>
          </div>) },
      ]} />
      <div className="cv-panel p-3 flex items-center gap-2 flex-wrap text-sm">
        <span className="font-medium">New blackout window</span>
        <input aria-label="New window name" placeholder="Name" className="border rounded px-2 py-1" value={nw.name} onChange={(e) => setNw({ ...nw, name: e.target.value })} />
        <Num value={nw.start} max={23} label="New window start" onChange={(v) => setNw({ ...nw, start: v })} />
        <Num value={nw.end} max={23} label="New window end" onChange={(v) => setNw({ ...nw, end: v })} />
        <button type="button" className="cv-btn-sm" disabled={busy || !nw.name}
          onClick={() => run(act(sessionId, 'op_window_create', nw), 'Window created')}>Create</button>
      </div>
    </Page>
  )
}

/* ── Activity control ──────────────────────────────────────────────────────── */
function ActivityControl({ st, sessionId, busy, run }) {
  const a = st.cvx?.activity || { commcell: {}, clients: {} }
  const Toggle = ({ scope, client, op, on }) => (
    <label className="inline-flex items-center gap-1 text-sm mr-4">
      <input type="checkbox" checked={on} disabled={busy} aria-label={`${op} activity ${client || 'CommCell'}`}
        onChange={(e) => run(act(sessionId, 'set_activity', { scope, client, operation: op, enabled: e.target.checked }), 'Activity updated')} />
      {op}
    </label>
  )
  return (
    <Page title="Activity control" hint="Switches backup and restore on or off for the whole CommCell or for one client. Disabled activity makes jobs wait.">
      <div className="cv-panel p-4"><div className="font-medium mb-2">CommCell</div>
        <Toggle scope="commcell" op="backup" on={a.commcell.backup !== false} />
        <Toggle scope="commcell" op="restore" on={a.commcell.restore !== false} />
      </div>
      <div className="cv-panel p-4 space-y-2"><div className="font-medium">Clients</div>
        {(st.clients || []).map((c) => (
          <div key={c.name} className="flex items-center gap-3"><span className="w-28 text-sm">{c.name}</span>
            <Toggle scope="client" client={c.name} op="backup" on={(a.clients[c.name]?.backup) !== false} />
            <Toggle scope="client" client={c.name} op="restore" on={(a.clients[c.name]?.restore) !== false} />
          </div>
        ))}
      </div>
    </Page>
  )
}

/* ── Security ──────────────────────────────────────────────────────────────── */
function Security({ st, sessionId, busy, run }) {
  const sec = st.cvx?.security || { users: [], roles: {}, client_groups: {}, associations: [], access_checks: [] }
  const perms = st.cvx?.permissions || []
  const [a, setA] = useState({ user: '', role: '', entity_type: 'client', entity: '' })
  const [eff, setEff] = useState({ user: '', client: '' })
  const [role, setRole] = useState('')
  const [perm, setPerm] = useState('')
  const entities = a.entity_type === 'client' ? (st.clients || []).map((c) => c.name) : a.entity_type === 'client_group' ? Object.keys(sec.client_groups) : []
  const last = (sec.access_checks || []).slice(-1)[0]
  return (
    <Page title="Security" hint="Users get a role on an entity (the CommCell, a client group or a client). A permission applies only to the entities the association covers.">
      <div className="cv-panel p-3 text-sm space-y-1">
        <div className="font-medium">Roles</div>
        {Object.entries(sec.roles).map(([n, r]) => <div key={n} className="text-xs"><strong>{n}</strong>{r.system ? ' (built in)' : ''}: {r.permissions.join(', ')}</div>)}
        <div className="flex gap-2 items-center flex-wrap pt-1">
          <select aria-label="Role to edit" className="border rounded px-2 py-1 text-sm" value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="">Role…</option>{Object.entries(sec.roles).filter(([, r]) => !r.system).map(([n]) => <option key={n}>{n}</option>)}</select>
          <select aria-label="Permission" className="border rounded px-2 py-1 text-sm" value={perm} onChange={(e) => setPerm(e.target.value)}>
            <option value="">Permission…</option>{perms.map((p) => <option key={p}>{p}</option>)}</select>
          <button type="button" className="cv-btn-sm" disabled={busy || !role || !perm} onClick={() => run(act(sessionId, 'role_permission', { role, permission: perm, grant: true }), 'Permission granted')}>Grant</button>
          <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy || !role || !perm} onClick={() => run(act(sessionId, 'role_permission', { role, permission: perm, grant: false }), 'Permission revoked')}>Revoke</button>
        </div>
      </div>
      <SimDataTable rowKey="k" rows={sec.associations.map((x, i) => ({ k: i, ...x, entity_label: `${x.entity.type}: ${x.entity.name || 'all'}` }))} searchKeys={['user', 'role']}
        emptyMessage="No associations." columns={[
          { key: 'user', label: 'User' }, { key: 'role', label: 'Role' }, { key: 'entity_label', label: 'Entity' },
          { key: 'a', label: '', render: (x) => <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
            onClick={() => run(act(sessionId, 'assoc_remove', { user: x.user, role: x.role, entity_type: x.entity.type, entity: x.entity.name }), 'Association removed')}>Remove</button> },
        ]} />
      <div className="cv-panel p-3 flex gap-2 items-center flex-wrap text-sm">
        <span className="font-medium">Add association</span>
        <select aria-label="Association user" className="border rounded px-2 py-1" value={a.user} onChange={(e) => setA({ ...a, user: e.target.value })}><option value="">User…</option>{sec.users.map((u) => <option key={u.name}>{u.name}</option>)}</select>
        <select aria-label="Association role" className="border rounded px-2 py-1" value={a.role} onChange={(e) => setA({ ...a, role: e.target.value })}><option value="">Role…</option>{Object.keys(sec.roles).map((n) => <option key={n}>{n}</option>)}</select>
        <select aria-label="Association entity type" className="border rounded px-2 py-1" value={a.entity_type} onChange={(e) => setA({ ...a, entity_type: e.target.value, entity: '' })}><option value="client">client</option><option value="client_group">client group</option><option value="commcell">CommCell</option></select>
        {a.entity_type !== 'commcell' && <select aria-label="Association entity" className="border rounded px-2 py-1" value={a.entity} onChange={(e) => setA({ ...a, entity: e.target.value })}><option value="">Entity…</option>{entities.map((n) => <option key={n}>{n}</option>)}</select>}
        <button type="button" className="cv-btn-sm" disabled={busy || !a.user || !a.role} onClick={() => run(act(sessionId, 'assoc_add', a), 'Association added')}>Add</button>
      </div>
      <div className="cv-panel p-3 flex gap-2 items-center flex-wrap text-sm">
        <span className="font-medium">Effective access</span>
        <select aria-label="Effective access user" className="border rounded px-2 py-1" value={eff.user} onChange={(e) => setEff({ ...eff, user: e.target.value })}><option value="">User…</option>{sec.users.map((u) => <option key={u.name}>{u.name}</option>)}</select>
        <select aria-label="Effective access client" className="border rounded px-2 py-1" value={eff.client} onChange={(e) => setEff({ ...eff, client: e.target.value })}><option value="">Client…</option>{(st.clients || []).map((c) => <option key={c.name}>{c.name}</option>)}</select>
        <button type="button" className="cv-btn-sm" disabled={busy || !eff.user || !eff.client} onClick={() => run(act(sessionId, 'effective_access', eff), 'Access checked')}>Check</button>
        {last && <span className="text-xs">Last check: {last.user} on {last.client}: {last.permissions.length ? last.permissions.join(', ') : 'no access'}</span>}
      </div>
    </Page>
  )
}

/* ── CommServe DR ──────────────────────────────────────────────────────────── */
function Dr({ st, sessionId, busy, run }) {
  const dr = st.cvx?.dr || {}
  const [f, setF] = useState(null)
  const v = f || { export_path: dr.export_path || '', retain_days: dr.retain_days ?? 3, schedule: dr.schedule || '', enabled: !!dr.enabled, upload: !!dr.upload }
  const set = (k, val) => setF({ ...v, [k]: val })
  return (
    <Page title="CommServe disaster recovery" hint="The DR set (database dump and configuration) must be exported somewhere that survives the CommServe.">
      <div className="cv-panel p-4 space-y-3 max-w-2xl text-sm">
        <label className="block">Export location
          <input aria-label="DR export location" className="w-full mt-1 border rounded px-2 py-1.5 font-mono" value={v.export_path} onChange={(e) => set('export_path', e.target.value)} /></label>
        <div className="flex gap-4 flex-wrap items-center">
          <label>Retention (days) <Num value={v.retain_days} min={1} max={365} label="DR retention days" onChange={(x) => set('retain_days', x)} /></label>
          <label>Schedule (cron) <input aria-label="DR schedule" className="border rounded px-2 py-1 font-mono w-32" placeholder="0 6 * * *" value={v.schedule} onChange={(e) => set('schedule', e.target.value)} /></label>
          <label className="flex items-center gap-1"><input type="checkbox" checked={v.enabled} onChange={(e) => set('enabled', e.target.checked)} /> Schedule enabled</label>
          <label className="flex items-center gap-1"><input type="checkbox" checked={v.upload} onChange={(e) => set('upload', e.target.checked)} /> Upload a copy to the cloud library</label>
        </div>
        <div className="flex gap-2">
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={async () => { await run(act(sessionId, 'dr_configure', { ...v, retain_days: Number(v.retain_days) }), 'DR settings saved'); setF(null) }}>Save</button>
          <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => run(act(sessionId, 'dr_run', {}), 'DR backup completed')}>Back up now</button>
        </div>
        <div className="text-xs text-slate-600">Last successful DR backup: {dr.last_ok ? `${dr.last_path} (${dr.last_size_mb} MB)` : 'never'}{dr.last_error ? <span className="block text-red-600">{dr.last_error}</span> : null}</div>
      </div>
    </Page>
  )
}

/* ── Alerts and email server ───────────────────────────────────────────────── */
function Alerts({ st, sessionId, busy, run }) {
  const al = st.cvx?.alerts || { smtp: {}, rules: [], log: [] }
  const [smtp, setSmtp] = useState(null)
  const [rcpt, setRcpt] = useState({})
  const s = smtp || { server: al.smtp.server, port: al.smtp.port, tls: al.smtp.tls, sender: al.smtp.sender }
  return (
    <Page title="Alerts and email server" hint="An alert needs a working email server and a valid recipient. Send a test message after every change to the server settings.">
      <div className="cv-panel p-4 space-y-2 max-w-2xl text-sm">
        <div className="font-medium">Email server</div>
        <div className="flex gap-2 flex-wrap items-center">
          <input aria-label="SMTP server" className="border rounded px-2 py-1 w-48" value={s.server || ''} onChange={(e) => setSmtp({ ...s, server: e.target.value })} />
          <Num value={s.port ?? 25} min={1} max={65535} label="SMTP port" onChange={(v) => setSmtp({ ...s, port: v })} />
          <select aria-label="SMTP encryption" className="border rounded px-2 py-1" value={s.tls} onChange={(e) => setSmtp({ ...s, tls: e.target.value })}><option value="none">none</option><option value="starttls">STARTTLS</option><option value="ssl">SSL/TLS</option></select>
          <input aria-label="SMTP sender" className="border rounded px-2 py-1 w-52" value={s.sender || ''} onChange={(e) => setSmtp({ ...s, sender: e.target.value })} />
          <button type="button" className="cv-btn-sm" disabled={busy} onClick={async () => { await run(act(sessionId, 'smtp_configure', { ...s, port: Number(s.port) }), 'Email server saved'); setSmtp(null) }}>Save</button>
          <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => run(act(sessionId, 'smtp_test', {}), 'Test message sent')}>Send test</button>
        </div>
        <div className="text-xs"><SimStatusBadge status={al.smtp.tested_ok ? 'success' : 'warning'} label={al.smtp.tested_ok ? 'last test passed' : 'not verified'} />{al.smtp.last_test ? <span className="ml-2 text-slate-600">{al.smtp.last_test}</span> : null}</div>
      </div>
      <SimDataTable rowKey="name" rows={al.rules} columns={[
        { key: 'name', label: 'Alert' }, { key: 'criteria', label: 'Criteria' }, { key: 'severity', label: 'Severity' },
        { key: 'recipients', label: 'Recipients', render: (r) => (
          <div className="flex gap-1 items-center"><input aria-label={`Recipients of ${r.name}`} className="border rounded px-2 py-1 text-xs w-56" value={rcpt[r.name] ?? r.recipients.join(', ')} onChange={(e) => setRcpt({ ...rcpt, [r.name]: e.target.value })} />
            <button type="button" className="cv-btn-sm" disabled={busy} onClick={() => run(act(sessionId, 'alert_update', { name: r.name, recipients: rcpt[r.name] ?? r.recipients.join(', ') }), 'Alert updated')}>Save</button></div>) },
        { key: 'enabled', label: 'State', render: (r) => (
          <div className="flex gap-2 items-center"><SimStatusBadge status={r.enabled ? 'success' : 'disabled'} label={r.enabled ? 'enabled' : 'disabled'} />
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => run(act(sessionId, 'alert_update', { name: r.name, enabled: !r.enabled }), 'Alert updated')}>{r.enabled ? 'Disable' : 'Enable'}</button></div>) },
      ]} emptyMessage="No alerts configured." />
      <SimDataTable rowKey="k" rows={(al.log || []).map((l, i) => ({ k: i, ...l }))} searchKeys={['alert', 'to', 'status']} columns={[
        { key: 'time', label: 'Time' }, { key: 'alert', label: 'Alert' }, { key: 'job', label: 'Job' }, { key: 'to', label: 'To' },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'delivered' ? 'success' : 'error'} label={r.status} /> },
      ]} emptyMessage="The alert log is empty: no alert has fired." />
    </Page>
  )
}

/* ── Throttling ────────────────────────────────────────────────────────────── */
function Throttle({ st, sessionId, busy, run }) {
  const [v, setV] = useState({})
  const win = st.cvx?.aux_window_h ?? 8
  return (
    <Page title="Network throttling" hint={`Caps the bandwidth between two endpoints. A copy that cannot finish inside its ${win} h copy window fails.`}>
      <SimDataTable rowKey="id" rows={st.cvx?.throttle || []} emptyMessage="No throttle rules." columns={[
        { key: 'name', label: 'Rule' }, { key: 'from', label: 'From' }, { key: 'to', label: 'To' },
        { key: 'mbps', label: 'Limit (Mbps)', render: (r) => (
          <div className="flex gap-1 items-center"><Num value={v[r.id] ?? r.mbps} min={0} max={10000} label={`Limit of ${r.name}`} onChange={(x) => setV({ ...v, [r.id]: x })} />
            <button type="button" className="cv-btn-sm" disabled={busy} onClick={() => run(act(sessionId, 'throttle_set', { id: r.id, mbps: v[r.id] ?? r.mbps }), 'Throttle saved')}>Save</button></div>) },
      ]} />
      <p className="text-xs text-slate-500">0 means unlimited.</p>
    </Page>
  )
}

/* ── Data aging etc. wiring ────────────────────────────────────────────────── */
export function renderCommvaultOpsPage({ nav, st, sessionId, busy, run }) {
  const p = { st, sessionId, busy, run }
  switch (nav) {
    case 'dashboard': return <Dashboard st={st} />
    case 'databases': return <Databases {...p} />
    case 'plans': return <Plans {...p} />
    case 'sla': return <SlaReport st={st} />
    case 'ddb': return <Ddb {...p} />
    case 'media-agents': return <MediaAgents {...p} />
    case 'aging': return <Aging {...p} />
    case 'op-windows': return <OpWindows {...p} />
    case 'activity-control': return <ActivityControl {...p} />
    case 'security': return <Security {...p} />
    case 'dr': return <Dr {...p} />
    case 'alerts': return <Alerts {...p} />
    case 'throttle': return <Throttle {...p} />
    default: return null
  }
}

/* ── Client network dialog ─────────────────────────────────────────────────── */
export function ClientNetworkModal({ client, st, sessionId, busy, run, onClose }) {
  const net = (st.cvx?.net || {})[client] || null
  const [port, setPort] = useState(8400)
  const mas = (st.media_agents || []).map((m) => m.name)
  return (
    <SimModal shellClass="cv-shell" open={!!client} onClose={onClose} title={`Network and services: ${client || ''}`}
      footer={<button type="button" className="cv-btn-primary" onClick={onClose}>Close</button>}>
      {!net ? <p className="text-sm text-slate-600">No network configuration.</p> : (
        <div className="space-y-3 text-sm">
          <div>Commvault services: <strong>{net.services}</strong>
            <button type="button" className="cv-btn-sm ml-2" disabled={busy} onClick={() => run(act(sessionId, 'client_services', { client, op: 'restart' }), 'Services restarted')}>Restart services</button></div>
          <div>Host firewall: <strong>{net.fw_enabled ? 'on' : 'off'}</strong>
            <button type="button" className="cv-btn-sm cv-btn-outline ml-2" disabled={busy} onClick={() => run(act(sessionId, 'client_firewall_power', { client, enabled: !net.fw_enabled }), 'Firewall updated')}>{net.fw_enabled ? 'Turn off' : 'Turn on'}</button></div>
          <table className="text-xs w-full"><thead><tr className="text-left text-slate-500"><th>Port</th><th>Rule</th></tr></thead>
            <tbody>{net.fw.map((r) => <tr key={r.port}><td>{r.port}</td><td>{r.action}
              <button type="button" className="cv-btn-sm cv-btn-outline ml-2" disabled={busy}
                onClick={() => run(act(sessionId, 'client_firewall', { client, port: r.port, rule: r.action === 'allow' ? 'block' : 'allow' }), 'Rule updated')}>{r.action === 'allow' ? 'Block' : 'Allow'}</button></td></tr>)}</tbody></table>
          <div className="flex gap-2 items-center"><input type="number" aria-label="Firewall port" value={port} onChange={(e) => setPort(e.target.value)} className="w-24 border rounded px-2 py-1" />
            <button type="button" className="cv-btn-sm" disabled={busy} onClick={() => run(act(sessionId, 'client_firewall', { client, port: Number(port), rule: 'allow' }), 'Port allowed')}>Allow port</button></div>
          <div>Connection: <select aria-label="Network route" className="border rounded px-2 py-1" value={net.route} disabled={busy}
            onChange={(e) => run(act(sessionId, 'client_route', { client, via: e.target.value }), 'Route updated')}>
            <option value="direct">direct to the CommServe</option>{mas.map((m) => <option key={m} value={m}>through proxy {m}</option>)}</select></div>
        </div>
      )}
    </SimModal>
  )
}
