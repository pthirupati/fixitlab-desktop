import { useState } from 'react'

// Administration pages added with the second family of graded PeopleSoft labs: a psadmin/tmadmin console with the
// performance check, tablespaces, report repository, query access, nVision scope, workflow worklist and directory
// authentication. Every control calls one engine action through `act(action, payload)`.

const BLUE = '#1b3a5c'
const td = 'px-2 py-1.5 border-t border-slate-100 align-top'
const inputCls = 'border border-slate-300 rounded px-2 py-1 text-sm bg-white text-slate-800'

function Panel({ title, children }) {
  return (
    <section className="bg-white rounded border border-slate-200">
      <div className="px-3 py-2 text-sm font-medium text-slate-700 border-b border-slate-100">{title}</div>
      <div className="p-3 overflow-x-auto">{children}</div>
    </section>
  )
}

function Btn({ children, onClick, disabled, testid, tone = 'primary' }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} data-testid={testid}
      style={tone === 'primary' ? { background: BLUE, color: '#fff' } : undefined}
      className={`text-xs px-2 py-1 rounded disabled:opacity-50 ${tone === 'primary' ? '' : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'}`}>
      {children}
    </button>
  )
}

function Grid({ head, children }) {
  return (
    <table className="w-full text-sm">
      <thead><tr className="text-left text-xs text-slate-500">{head.map((h) => <th key={h} className="px-2 py-1 font-medium">{h}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  )
}

function Console({ act, busy, adm }) {
  const [line, setLine] = useState('')
  const [hist, setHist] = useState([])
  const run = async () => {
    const l = line.trim()
    if (!l) return
    const res = await act('ps_cli', { line: l })
    setHist((h) => [...h, { l, out: res?.output ?? res?.error ?? '' }].slice(-12))
    setLine('')
  }
  return (
    <div className="space-y-5">
      <div className={`px-3 py-2 rounded border text-sm ${adm.perf_ok ? 'border-emerald-300 bg-emerald-50 text-emerald-800' : 'border-amber-300 bg-amber-50 text-amber-900'}`} data-testid="adm-perf" role="status">
        {adm.load_users} concurrent users. {adm.perf_ok ? 'PIA response time is normal.' : adm.perf_why}
      </div>
      <Panel title="PSADMIN / tmadmin console">
        <div className="text-xs text-slate-500 mb-2">Commands: psadmin -c status|boot|shutdown|restart|purge -d HCM92|peoplesoft|HCM92NT|HCM92UX; tmadmin psr | pq | pclt.</div>
        <pre className="bg-slate-900 text-slate-100 text-xs rounded p-2 min-h-[8rem] max-h-80 overflow-auto whitespace-pre-wrap font-mono" data-testid="cli-out">
          {hist.length === 0 ? 'No commands run yet.' : hist.map((h) => `$ ${h.l}\n${h.out}`).join('\n\n')}
        </pre>
        <div className="flex gap-2 mt-2">
          <input className={`${inputCls} flex-1 font-mono`} aria-label="Command line" value={line} data-testid="cli-in" placeholder="tmadmin pq"
            onChange={(e) => setLine(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') run() }} />
          <Btn testid="cli-run" disabled={busy} onClick={run}>Run</Btn>
        </div>
      </Panel>
      <Panel title="Domain uptime">
        <Grid head={['Domain', 'Uptime', 'Boot count']}>
          {Object.entries(adm.uptime || {}).map(([k, v]) => <tr key={k}><td className={`${td} font-mono`}>{k}</td><td className={td}>{v.uptime}</td><td className={td}>{v.boot}</td></tr>)}
        </Grid>
      </Panel>
    </div>
  )
}

function Database({ act, busy, adm }) {
  const [mb, setMb] = useState({})
  const [days, setDays] = useState(90)
  const pct = Math.round((100 * adm.repo.used_gb) / adm.repo.capacity_gb)
  return (
    <div className="space-y-5">
      <Panel title="Database tablespaces">
        <Grid head={['Tablespace', 'Size (MB)', 'Used (MB)', 'Autoextend', 'Datafiles', 'Actions']}>
          {Object.entries(adm.tablespaces).map(([k, t]) => (
            <tr key={k} data-testid={`ts-${k}`}>
              <td className={`${td} font-mono`}>{k}</td><td className={td}>{t.size_mb}</td>
              <td className={`${td} ${t.used_mb >= t.size_mb ? 'text-red-700 font-medium' : ''}`}>{t.used_mb}</td>
              <td className={td}>{t.autoextend ? 'ON' : 'OFF'}</td><td className={td}>{t.datafiles}</td>
              <td className={td}>
                <div className="flex gap-1 items-center flex-wrap">
                  <input type="number" className={`${inputCls} w-24`} aria-label={`Datafile size for ${k}`} value={mb[k] ?? 2048} onChange={(e) => setMb({ ...mb, [k]: e.target.value })} />
                  <Btn testid={`ts-add-${k}`} disabled={busy} onClick={() => act('ts_add_datafile', { tablespace: k, size_mb: Number(mb[k] ?? 2048) })}>Add datafile</Btn>
                  <Btn tone="secondary" testid={`ts-auto-${k}`} disabled={busy} onClick={() => act('ts_autoextend', { tablespace: k, enabled: !t.autoextend })}>{t.autoextend ? 'Autoextend off' : 'Autoextend on'}</Btn>
                </div>
              </td>
            </tr>
          ))}
        </Grid>
        <div className="text-xs text-slate-500 mt-2">Row counts: {Object.entries(adm.tables).map(([k, v]) => `${k} ${v.toLocaleString()}`).join(' · ')}</div>
      </Panel>
      <Panel title="Report repository">
        <div className="text-sm mb-2" data-testid="repo-usage">{adm.repo.used_gb} of {adm.repo.capacity_gb} GB used ({pct}%) · {adm.repo.reports.length} reports</div>
        <div className="h-2 rounded bg-slate-200 overflow-hidden mb-2"><div className="h-full" style={{ width: `${Math.min(100, pct)}%`, background: pct >= 90 ? '#dc2626' : BLUE }} /></div>
        <div className="flex gap-2 items-center flex-wrap">
          <Btn tone="secondary" testid="repo-view" disabled={busy} onClick={() => act('view_repo', {})}>Refresh</Btn>
          <span className="text-xs">Purge reports older than</span>
          <input type="number" className={`${inputCls} w-20`} aria-label="Purge older than days" value={days} onChange={(e) => setDays(e.target.value)} />
          <span className="text-xs">days</span>
          <Btn testid="repo-purge" disabled={busy} onClick={() => act('purge_reports', { older_than_days: Number(days) })}>Purge</Btn>
        </div>
      </Panel>
    </div>
  )
}

function Apps({ act, busy, adm, state }) {
  const [pl, setPl] = useState('')
  const [grp, setGrp] = useState('')
  const [rows, setRows] = useState(null)
  const [nv, setNv] = useState(null)
  const [to, setTo] = useState({})
  const q = adm.query
  const scopes = adm.nvision.scopes
  const users = state.ops.users.map((u) => u.oprid)
  return (
    <div className="space-y-5">
      <Panel title={`PS Query (signed in as ${state.summary?.current_oprid || 'PS'})`}>
        {q.queries.map((x) => (
          <div key={x.name} className="flex gap-2 items-center mb-2"><span className="font-mono text-sm">{x.name}</span>
            <span className="text-xs text-slate-500">access group {x.group}</span>
            <Btn testid={`query-run-${x.name}`} disabled={busy} onClick={async () => { const r = await act('run_query', { query: x.name }); setRows(r?.ok ? r.rows : { error: r?.error || 'Query failed' }) }}>Run</Btn></div>
        ))}
        {rows && (Array.isArray(rows)
          ? <Grid head={Object.keys(rows[0] || {})}>{rows.map((r, i) => <tr key={i}>{Object.values(r).map((v, j) => <td key={j} className={td}>{String(v)}</td>)}</tr>)}</Grid>
          : <div className="text-sm text-red-700" data-testid="query-error">{rows.error}</div>)}
        <div className="text-xs text-slate-500 mt-3">Query access groups by permission list:</div>
        <Grid head={['Permission list', 'Groups']}>
          {Object.entries(q.permlist_groups).map(([k, v]) => <tr key={k}><td className={`${td} font-mono`}>{k}</td><td className={td}>{v.join(', ') || 'none'}</td></tr>)}
        </Grid>
        <div className="flex gap-2 items-center mt-2 flex-wrap">
          <select className={inputCls} aria-label="Permission list" value={pl} onChange={(e) => setPl(e.target.value)}><option value="">Permission list…</option>{Object.keys(q.permlist_groups).map((k) => <option key={k}>{k}</option>)}</select>
          <select className={inputCls} aria-label="Query access group" value={grp} onChange={(e) => setGrp(e.target.value)}><option value="">Access group…</option>{q.groups.map((k) => <option key={k}>{k}</option>)}</select>
          <Btn testid="qgrp-add" disabled={busy || !pl || !grp} onClick={() => act('set_query_group', { permission_list: pl, group: grp })}>Add group</Btn>
          <Btn tone="secondary" disabled={busy || !pl || !grp} onClick={() => act('set_query_group', { permission_list: pl, group: grp, remove: true })}>Remove</Btn>
        </div>
      </Panel>
      <Panel title="nVision">
        {Object.entries(adm.nvision.layouts).map(([k, l]) => (
          <div key={k} className="text-sm mb-1"><span className="font-mono">{k}</span> reports on {l.business_units.join(', ')} ({l.descr})</div>
        ))}
        <Grid head={['Scope', 'Business units', '']}>
          {Object.entries(scopes).map(([k, v]) => (
            <tr key={k}><td className={`${td} font-mono`}>{k}</td>
              <td className={td}><input className={`${inputCls} w-48`} aria-label={`Business units of ${k}`} defaultValue={v.business_units.join(', ')} key={v.business_units.join(',')} onChange={(e) => setTo({ ...to, [k]: e.target.value })} /></td>
              <td className={td}><Btn testid={`nv-save-${k}`} disabled={busy} onClick={() => act('set_nv_scope', { scope: k, business_units: to[k] ?? v.business_units.join(', ') })}>Save scope</Btn></td></tr>
          ))}
        </Grid>
        <div className="mt-2 flex gap-2 items-center">
          <Btn testid="nv-run" disabled={busy} onClick={async () => { const r = await act('run_nvision', { layout: 'FIN_TRIAL_BAL', scope: 'SCOPE_US' }); setNv(r?.message || r?.error) }}>Run FIN_TRIAL_BAL with SCOPE_US</Btn>
          {nv && <span className="text-sm" data-testid="nv-result">{nv}</span>}
        </div>
      </Panel>
      <Panel title="Workflow worklist">
        <div className="mb-2"><Btn tone="secondary" testid="wf-view" disabled={busy} onClick={() => act('wf_view', {})}>Refresh worklist</Btn></div>
        <Grid head={['Item', 'Description', 'Routed to', 'Status', 'Actions']}>
          {adm.workflow.items.map((it) => (
            <tr key={it.id} data-testid={`wf-${it.id}`}><td className={`${td} font-mono`}>{it.id}</td><td className={td}>{it.descr}<div className="text-[11px] text-slate-500">{it.history.join(' → ')}</div></td>
              <td className={td}>{it.approver}</td><td className={td}>{it.status}</td>
              <td className={td}><div className="flex gap-1 items-center flex-wrap">
                <select className={inputCls} aria-label={`Reassign ${it.id} to`} value={to[it.id] || ''} onChange={(e) => setTo({ ...to, [it.id]: e.target.value })}><option value="">Reassign to…</option>{users.map((u) => <option key={u}>{u}</option>)}</select>
                <Btn testid={`wf-reassign-${it.id}`} disabled={busy || !to[it.id]} onClick={() => act('wf_reassign', { id: it.id, to: to[it.id] })}>Reassign</Btn>
                <Btn tone="secondary" testid={`wf-approve-${it.id}`} disabled={busy || it.status === 'approved'} onClick={() => act('wf_approve', { id: it.id })}>Approve (as signed-in user)</Btn></div></td></tr>
          ))}
          {adm.workflow.items.length === 0 && <tr><td className={td} colSpan={5}>The worklist is empty.</td></tr>}
        </Grid>
      </Panel>
    </div>
  )
}

function Auth({ act, busy, adm }) {
  const l = adm.ldap
  const [f, setF] = useState({ host: l.host, port: l.port, ssl: l.ssl, bind_dn: l.bind_dn, bind_password: '' })
  const [msg, setMsg] = useState('')
  const [oprid, setOprid] = useState('TBECKER')
  return (
    <div className="space-y-5">
      <Panel title="Directory authentication (LDAP)">
        <div className="grid grid-cols-2 gap-2 max-w-2xl text-sm">
          <label>Host<input className={`${inputCls} w-full`} aria-label="LDAP host" value={f.host} onChange={(e) => setF({ ...f, host: e.target.value })} /></label>
          <label>Port<input type="number" className={`${inputCls} w-full`} aria-label="LDAP port" value={f.port} onChange={(e) => setF({ ...f, port: e.target.value })} /></label>
          <label>Bind DN<input className={`${inputCls} w-full`} aria-label="Bind DN" value={f.bind_dn} onChange={(e) => setF({ ...f, bind_dn: e.target.value })} /></label>
          <label>Bind password<input type="password" className={`${inputCls} w-full`} aria-label="Bind password" value={f.bind_password} onChange={(e) => setF({ ...f, bind_password: e.target.value })} placeholder={l.bind_state === 'ok' ? '(unchanged)' : 'expired: set a new one'} /></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={f.ssl} onChange={(e) => setF({ ...f, ssl: e.target.checked })} /> Use SSL/TLS</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={l.auth_enabled} onChange={(e) => act('ldap_set', { auth_enabled: e.target.checked })} /> Directory authentication enabled</label>
        </div>
        <div className="flex gap-2 mt-3 items-center flex-wrap">
          <Btn testid="ldap-save" disabled={busy} onClick={() => act('ldap_set', { ...f, port: Number(f.port), ...(f.bind_password ? {} : { bind_password: undefined }) })}>Save</Btn>
          <Btn tone="secondary" testid="ldap-test" disabled={busy} onClick={async () => { const r = await act('ldap_test', {}); setMsg(r?.ok ? r.message : r?.error) }}>Test connection</Btn>
          <input className={`${inputCls} w-32`} aria-label="Operator ID to sign in" value={oprid} onChange={(e) => setOprid(e.target.value)} />
          <Btn tone="secondary" testid="ldap-login" disabled={busy} onClick={async () => { const r = await act('ldap_login', { oprid }); setMsg(r?.ok ? r.message : r?.error) }}>Sign in through the directory</Btn>
        </div>
        <div className="text-sm mt-2" data-testid="ldap-msg">{msg || l.last_test}</div>
        <div className="text-xs text-slate-500 mt-1">Service account state: {l.bind_state === 'ok' ? 'valid' : 'password expired'}. Last test: {l.tested_ok ? 'passed' : 'not passed'}.</div>
      </Panel>
    </div>
  )
}

export default function AdminPanels({ section, state, act, busy }) {
  const adm = state.ops?.adm
  if (!adm) return <div className="text-sm text-slate-500">This lab has no administration objects.</div>
  if (section === 'ops_cli') return <Console act={act} busy={busy} adm={adm} />
  if (section === 'ops_db') return <Database act={act} busy={busy} adm={adm} />
  if (section === 'ops_apps') return <Apps act={act} busy={busy} adm={adm} state={state} />
  if (section === 'ops_auth') return <Auth act={act} busy={busy} adm={adm} />
  return null
}
