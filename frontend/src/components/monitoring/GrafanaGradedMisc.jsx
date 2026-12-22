import { useEffect, useState } from 'react'
import { Activity, ArrowLeft, CheckCircle2, Compass, Database, Play, Plus, Save, Trash2, XCircle } from 'lucide-react'
import { FlatChart } from './GrafanaGradedDash'

/** Explore, Connections and Administration for a GRADED lab. Explore queries THROUGH the selected data source (a failing or
 *  empty data source answers like it would in Grafana); the data source page is a real settings form whose "Save & test"
 *  saves the data source model and runs the test; users and teams are the lab's organisation. */

const slug = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

/* ── Explore ── */
export function ExplorePage({ g, ev, run, busy }) {
  const dss = g.datasources || []
  const def = dss.find((d) => d.isDefault) || dss[0]
  const [uid, setUid] = useState(def?.uid || '')
  const [expr, setExpr] = useState('up')
  const [res, setRes] = useState(null)
  const [tab, setTab] = useState('table')
  useEffect(() => { if (!uid && def) setUid(def.uid) }, [def, uid])
  const exec = async () => {
    const r = await run('mon_graf_explore', { uid, expr })
    setRes(r?.result || { status: 'error', error: r?.error || 'query failed' })
  }
  const rows = res?.status === 'success' ? (res.data?.result || []) : []
  const evals = ev?.datasources || []
  const dsState = evals.find((d) => d.uid === uid)
  return (
    <div className="mon-card !p-0 overflow-hidden" data-testid="gexplore">
      <div className="flex items-center justify-between gap-3 px-3 py-2.5 border-b border-[#262a45] flex-wrap">
        <div className="flex items-center gap-2"><Compass size={16} style={{ color: '#f7913b' }} /><span className="mon-panel-title">Explore</span></div>
        <label className="flex items-center gap-1.5 text-xs text-[#8a93b2]"><Database size={13} />
          <select aria-label="Data source" data-testid="gexplore-ds" className="mon-input !py-1 !text-xs" value={uid} onChange={(e) => setUid(e.target.value)}>
            {dss.map((d) => <option key={d.uid} value={d.uid}>{d.name}{d.isDefault ? ' (default)' : ''}</option>)}
          </select>
          {dsState && !dsState.ok && <span className="mon-badge mon-badge-down" title={dsState.message}>failing</span>}
        </label>
      </div>
      <div className="p-3">
        <div className="flex gap-2 items-start">
          <textarea aria-label="Explore query" data-testid="gexplore-expr" rows={2} spellCheck={false} className="mon-input flex-1 font-mono" value={expr}
            onChange={(e) => setExpr(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && e.shiftKey) { e.preventDefault(); exec() } }} placeholder="Enter a PromQL query (Shift+Enter to run)" />
          <button type="button" className="mon-btn-primary" disabled={busy || !uid} data-testid="gexplore-run" onClick={exec}><Play size={13} /> Run query</button>
        </div>
        {res?.status === 'error' && <div className="mon-banner mon-banner-err mt-3" data-testid="gexplore-error">{res.error}</div>}
        {res?.status === 'success' && (
          <div className="mt-3">
            <div className="flex gap-1 mb-2">{['table', 'graph'].map((k) => <button key={k} type="button" className={`mon-tab ${tab === k ? 'mon-tab-active' : ''}`} onClick={() => setTab(k)}>{k === 'table' ? 'Table' : 'Graph'}</button>)}</div>
            {rows.length === 0 ? <div className="mon-panel-sub text-center py-6" data-testid="gexplore-empty">No data</div> : tab === 'graph' ? (
              <FlatChart rows={rows.map((r) => ({ labels: r.metric, value: Number(r.value[1]), display: r.value[1] }))} />
            ) : (
              <table className="mon-table" data-testid="gexplore-result"><tbody>{rows.slice(0, 80).map((r, i) => <tr key={i}><td className="font-mono">{Object.entries(r.metric).map(([k, v]) => (k === '__name__' ? v : `${k}="${v}"`)).join(' ')}</td><td className="text-right font-mono">{r.value[1]}</td></tr>)}</tbody></table>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

/* ── Connections ── */
function DatasourceForm({ ds, isNew, run, busy, onBack, evState }) {
  const jd = ds.jsonData || {}
  const sj = ds.secureJsonData || {}
  const [f, setF] = useState(() => ({
    name: ds.name || 'Prometheus', url: ds.url || 'http://prometheus:9090', access: ds.access || 'proxy', isDefault: !!ds.isDefault, interval: jd.timeInterval || '15s', method: jd.httpMethod || 'POST',
    basicAuth: !!ds.basicAuth, basicAuthUser: ds.basicAuthUser || '',
    headers: [1, 2, 3].map((i) => ({ name: jd[`httpHeaderName${i}`] || '', value: sj[`httpHeaderValue${i}`] || '' })).filter((h, i, a) => h.name || i === a.findIndex((x) => !x.name)),
  }))
  const [result, setResult] = useState(null)
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }))
  const model = () => {
    const jsonData = { ...jd, timeInterval: f.interval, httpMethod: f.method }
    const secure = { ...sj }
    ;[1, 2, 3].forEach((i) => { delete jsonData[`httpHeaderName${i}`]; delete secure[`httpHeaderValue${i}`] })
    f.headers.filter((h) => h.name.trim()).forEach((h, i) => { jsonData[`httpHeaderName${i + 1}`] = h.name.trim(); secure[`httpHeaderValue${i + 1}`] = h.value })
    const obj = { ...ds, uid: ds.uid || slug(f.name), name: f.name, type: 'prometheus', url: f.url, access: f.access, isDefault: f.isDefault, jsonData }
    if (Object.keys(secure).length) obj.secureJsonData = secure; else delete obj.secureJsonData
    if (f.basicAuth) { obj.basicAuth = true; obj.basicAuthUser = f.basicAuthUser } else { delete obj.basicAuth; delete obj.basicAuthUser }
    return obj
  }
  const saveAndTest = async () => {
    const obj = model()
    const saved = await run('mon_graf_save', { kind: 'datasource', json: JSON.stringify(obj), original: isNew ? undefined : ds.uid })
    if (!saved?.ok) { setResult({ ok: false, text: saved?.error || 'Save failed' }); return }
    const t = await run('mon_graf_test_datasource', { uid: obj.uid })
    setResult({ ok: !!t?.success, text: t?.message || t?.error })
  }
  const status = evState
  return (
    <div className="space-y-3" data-testid="gds-form">
      <button type="button" className="mon-tab flex items-center gap-2" onClick={onBack}><ArrowLeft size={14} /> Back to data sources</button>
      <div className="mon-card space-y-3">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div><div className="mon-panel-title flex items-center gap-2"><Database size={15} style={{ color: '#f7913b' }} /> {isNew ? 'New Prometheus data source' : ds.name}{ds.isDefault && <span className="mon-badge mon-badge-up">default</span>}</div>
            <div className="mon-panel-sub">{isNew ? 'uid will be generated from the name' : `uid ${ds.uid}`}</div></div>
          {!isNew && status && <span className={`mon-badge ${status.ok ? 'mon-badge-up' : 'mon-badge-down'}`}>{status.ok ? <CheckCircle2 size={12} /> : <XCircle size={12} />} {status.ok ? 'Working' : 'Error'}</span>}
        </div>
        <div className="grid sm:grid-cols-2 gap-3">
          <label className="text-xs text-[#8a93b2]">Name<input data-testid="gds-name" className="mon-input w-full" value={f.name} onChange={(e) => set('name', e.target.value)} /></label>
          <label className="text-xs text-[#8a93b2] flex items-end gap-2 pb-1"><input type="checkbox" data-testid="gds-default" checked={f.isDefault} onChange={(e) => set('isDefault', e.target.checked)} /> Default data source</label>
          <label className="text-xs text-[#8a93b2] sm:col-span-2">Prometheus server URL<input data-testid="gds-url" className="mon-input w-full font-mono" value={f.url} onChange={(e) => set('url', e.target.value)} /></label>
          <label className="text-xs text-[#8a93b2]">Access<select data-testid="gds-access" className="mon-input w-full" value={f.access} onChange={(e) => set('access', e.target.value)}><option value="proxy">Server (default)</option><option value="direct">Browser</option></select></label>
          <label className="text-xs text-[#8a93b2]">Scrape interval<input data-testid="gds-interval" className="mon-input w-full" value={f.interval} onChange={(e) => set('interval', e.target.value)} /></label>
          <label className="text-xs text-[#8a93b2]">HTTP method<select data-testid="gds-method" className="mon-input w-full" value={f.method} onChange={(e) => set('method', e.target.value)}><option>POST</option><option>GET</option></select></label>
          <label className="text-xs text-[#8a93b2] flex items-end gap-2 pb-1"><input type="checkbox" data-testid="gds-basic" checked={f.basicAuth} onChange={(e) => set('basicAuth', e.target.checked)} /> Basic auth</label>
          {f.basicAuth && <label className="text-xs text-[#8a93b2]">User<input data-testid="gds-basic-user" className="mon-input w-full" value={f.basicAuthUser} onChange={(e) => set('basicAuthUser', e.target.value)} /></label>}
        </div>
        <div>
          <div className="mon-panel-sub mb-1">Custom HTTP headers</div>
          {f.headers.map((h, i) => (
            <div key={i} className="flex gap-2 mb-1">
              <input aria-label={`Header ${i + 1} name`} data-testid={`gds-hname-${i}`} placeholder="Header" className="mon-input !w-48" value={h.name} onChange={(e) => set('headers', f.headers.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
              <input aria-label={`Header ${i + 1} value`} data-testid={`gds-hvalue-${i}`} placeholder="Value" className="mon-input !w-48" value={h.value} onChange={(e) => set('headers', f.headers.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
            </div>
          ))}
          {f.headers.length < 3 && <button type="button" className="mon-btn" onClick={() => set('headers', [...f.headers, { name: '', value: '' }])}><Plus size={12} /> Add header</button>}
        </div>
        <div className="flex items-center gap-2">
          <button type="button" className="mon-btn-primary" disabled={busy || !f.name.trim()} data-testid="gds-save-test" onClick={saveAndTest}><Activity size={14} /> Save &amp; test</button>
          {!isNew && <button type="button" className="mon-btn" disabled={busy} data-testid="gds-delete" onClick={async () => { const r = await run('mon_graf_delete', { kind: 'datasource', key: ds.uid }); if (r?.ok) onBack() }}><Trash2 size={13} /> Delete</button>}
        </div>
        {result && (
          <div className={`mon-banner ${result.ok ? '' : 'mon-banner-err'}`} data-testid="gds-result">{result.ok ? <CheckCircle2 size={15} className="shrink-0" /> : <XCircle size={15} className="shrink-0" />}<span>{result.text}</span></div>
        )}
      </div>
    </div>
  )
}

export function ConnectionsPage({ g, ev, run, busy }) {
  const [sel, setSel] = useState(null)
  const dss = g.datasources || []
  if (sel) {
    const ds = sel === 'new' ? {} : dss.find((d) => d.uid === sel)
    if (sel === 'new' || ds) return <DatasourceForm key={sel} ds={ds} isNew={sel === 'new'} run={run} busy={busy} onBack={() => setSel(null)} evState={(ev?.datasources || []).find((d) => d.uid === sel)} />
  }
  return (
    <div data-testid="gconnections">
      <div className="flex justify-between items-center mb-3"><div className="mon-panel-title">Data sources</div>
        <button type="button" className="mon-btn-primary !text-xs flex items-center gap-1" data-testid="gds-new" onClick={() => setSel('new')}><Plus size={13} /> Add data source</button></div>
      <div className="space-y-2">
        {dss.map((d) => {
          const st = (ev?.datasources || []).find((x) => x.uid === d.uid) || { ok: true, message: '' }
          return (
            <button key={d.uid} type="button" onClick={() => setSel(d.uid)} data-testid={`gds-${d.uid}`} className="mon-card w-full text-left flex items-center justify-between gap-3 hover:border-[#f7913b]">
              <div className="min-w-0"><div className="mon-panel-title flex items-center gap-2"><Database size={14} style={{ color: '#f7913b' }} /> {d.name}{d.isDefault && <span className="mon-badge mon-badge-up">default</span>}</div>
                <div className="mon-panel-sub font-mono">{d.type} · {d.url}</div>{!st.ok && <div className="text-xs text-[#ffb4b4] mt-1">{st.message}</div>}</div>
              <span className={`mon-badge ${st.ok ? 'mon-badge-up' : 'mon-badge-down'}`}>{st.ok ? 'Working' : 'Error'}</span>
            </button>
          )
        })}
        {dss.length === 0 && <div className="mon-card mon-panel-sub text-center py-8">No data sources are configured.</div>}
      </div>
    </div>
  )
}

/* ── Administration ── */
export function AdminPage({ g, run, busy, child }) {
  const [tab, setTab] = useState(child === 'Teams' ? 'teams' : 'users')
  useEffect(() => { setTab(child === 'Teams' ? 'teams' : 'users') }, [child])
  const users = g.users || []
  const teams = g.teams || []
  const [newTeam, setNewTeam] = useState('')
  const [adding, setAdding] = useState({})
  const saveTeam = (t) => run('mon_graf_save', { kind: 'team', json: JSON.stringify(t), original: t.name })
  return (
    <div data-testid="gadmin">
      <div className="flex gap-1 mb-3">{[['users', 'Users'], ['teams', 'Teams']].map(([k, l]) => <button key={k} type="button" data-testid={`gadmin-tab-${k}`} className={`mon-tab ${tab === k ? 'mon-tab-active' : ''}`} onClick={() => setTab(k)}>{l}</button>)}</div>
      {tab === 'users' && (
        <table className="mon-table"><thead><tr><th>Login</th><th>Role</th><th>Teams</th></tr></thead><tbody>
          {users.map((u) => <tr key={u.login} data-testid={`guser-${u.login}`}><td className="font-mono">{u.login}</td><td>{u.role}</td><td>{teams.filter((t) => (t.members || []).includes(u.login)).map((t) => t.name).join(', ') || '—'}</td></tr>)}
          {users.length === 0 && <tr><td colSpan={3} className="mon-panel-sub text-center py-6">This lab has no extra users: only the organisation admin exists.</td></tr>}
        </tbody></table>
      )}
      {tab === 'teams' && (
        <div className="space-y-3">
          {teams.map((t) => (
            <div key={t.name} className="mon-card" data-testid={`gteam-${t.name}`}>
              <div className="mon-panel-title mb-2">{t.name} <span className="mon-panel-sub">({(t.members || []).length} members)</span></div>
              <div className="flex flex-wrap gap-2 mb-2">
                {(t.members || []).map((m) => (
                  <span key={m} className="mon-badge mon-badge-up">{m}
                    <button type="button" className="ml-1" aria-label={`Remove ${m} from ${t.name}`} data-testid={`gteam-remove-${t.name}-${m}`} disabled={busy} onClick={() => saveTeam({ ...t, members: t.members.filter((x) => x !== m) })}>×</button></span>
                ))}
                {(t.members || []).length === 0 && <span className="mon-panel-sub">No members.</span>}
              </div>
              <div className="flex gap-2">
                <select aria-label={`Add member to ${t.name}`} data-testid={`gteam-add-select-${t.name}`} className="mon-input" value={adding[t.name] || ''} onChange={(e) => setAdding({ ...adding, [t.name]: e.target.value })}>
                  <option value="">Select user…</option>{users.filter((u) => !(t.members || []).includes(u.login)).map((u) => <option key={u.login}>{u.login}</option>)}</select>
                <button type="button" className="mon-btn" disabled={busy || !adding[t.name]} data-testid={`gteam-add-${t.name}`} onClick={async () => { await saveTeam({ ...t, members: [...(t.members || []), adding[t.name]] }); setAdding({ ...adding, [t.name]: '' }) }}><Plus size={12} /> Add member</button>
              </div>
            </div>
          ))}
          {teams.length === 0 && <div className="mon-card mon-panel-sub text-center py-6">This lab has no teams.</div>}
          <div className="flex gap-2"><input aria-label="New team name" className="mon-input" placeholder="New team name" value={newTeam} onChange={(e) => setNewTeam(e.target.value)} />
            <button type="button" className="mon-btn" disabled={busy || !newTeam.trim()} onClick={async () => { const r = await run('mon_graf_save', { kind: 'team', json: JSON.stringify({ name: newTeam.trim(), members: [] }) }); if (r?.ok) setNewTeam('') }}><Save size={12} /> Create team</button></div>
        </div>
      )}
    </div>
  )
}

export function HomePage({ g }) {
  const items = [['Dashboards', (g.dashboards || []).length], ['Data sources', (g.datasources || []).length], ['Alert rules', (g.alert_rules || []).length], ['Contact points', (g.contact_points || []).length]]
  return (
    <div className="mon-card" data-testid="ghome">
      <div className="mon-panel-title mb-2">Welcome to Grafana</div>
      <p className="mon-panel-sub mb-3">This organisation holds exactly what the lab configured.</p>
      <div className="grid sm:grid-cols-4 gap-3">{items.map(([l, n]) => <div key={l} className="mon-card !p-3"><div className="mon-panel-sub">{l}</div><div className="text-xl font-semibold">{n}</div></div>)}</div>
    </div>
  )
}
