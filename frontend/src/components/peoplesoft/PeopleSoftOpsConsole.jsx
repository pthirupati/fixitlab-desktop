import { useState } from 'react'
import AdminPanels from './PeopleSoftAdminPanels'

// Administration pages for the graded (psft-*) PeopleSoft labs: Process Monitor with Server List, Integration
// Broker, security, PSADMIN domains, SetID control and a read-only SQL console. Every control calls one engine
// action through `act(action, payload)`; a graded lab refuses the legacy one-click rerun / restart-node verbs.

const BLUE = '#1b3a5c'
const STATUS = {
  queued: 'Queued', initiated: 'Initiated', processing: 'Processing', success: 'Success', error: 'Error',
  no_success: 'No Success', hold: 'Hold', cancelled: 'Cancelled', blocked: 'Blocked', running: 'Processing',
}
const STATUS_TONE = {
  success: 'text-emerald-700', error: 'text-red-700', no_success: 'text-amber-700', queued: 'text-slate-600',
  hold: 'text-slate-500', cancelled: 'text-slate-400', initiated: 'text-blue-700', processing: 'text-blue-700',
}
const DIST = { posted: 'Posted', not_posted: 'Not Posted' }

function Panel({ title, children, actions }) {
  return (
    <section className="bg-white rounded border border-slate-200">
      <div className="px-3 py-2 text-sm font-medium text-slate-700 border-b border-slate-100 flex items-center justify-between gap-2">
        <span>{title}</span>{actions}
      </div>
      <div className="p-3 overflow-x-auto">{children}</div>
    </section>
  )
}

function Btn({ children, onClick, disabled, testid, tone = 'primary' }) {
  const style = tone === 'primary' ? { background: BLUE, color: '#fff' } : undefined
  return (
    <button type="button" onClick={onClick} disabled={disabled} data-testid={testid} style={style}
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

const td = 'px-2 py-1.5 border-t border-slate-100 align-top'
const inputCls = 'border border-slate-300 rounded px-2 py-1 text-sm bg-white text-slate-800'

// ───────────────────────────── Process Monitor ─────────────────────────────

function ProcessMonitor({ state, act, busy }) {
  const ops = state.ops
  const runs = (state.inventory?.process?.runs || []).filter((r) => r.ops)
  const [detail, setDetail] = useState(null) // {instance, kind, lines}
  const [catEdit, setCatEdit] = useState({})
  const [form, setForm] = useState({ name: 'GL_JOURNAL_POST', run_control: '', server: ops.servers[0]?.name || 'PSNT', output_type: 'Web', output_dest: '', recurrence: '' })
  const [rc, setRc] = useState({ id: '', process: 'GL_JOURNAL_POST', params: '' })
  const [rec, setRec] = useState({ name: '', every_hours: 24, start_time: '02:00' })

  const open = async (instance, action, kind) => {
    const res = await act(action, { instance })
    const lines = res?.log || res?.trace || (res?.message ? [res.message] : [])
    setDetail({ instance, kind, lines })
  }
  const parseParams = (txt) => Object.fromEntries(txt.split(/[,\n]/).map((p) => p.split('=').map((x) => x.trim())).filter((p) => p[0] && p[1]))

  return (
    <div className="space-y-5">
      <Panel title="Process Scheduler — Server List" actions={<Btn tone="secondary" testid="ps-view-servers" disabled={busy} onClick={() => act('view_servers', {})}>Refresh</Btn>}>
        <Grid head={['Server', 'OS', 'Status', 'Last Update', 'Distribution Node', 'Domain', 'Max Concurrent by category']}>
          {ops.servers.map((s) => (
            <tr key={s.name} data-testid={`ps-server-${s.name}`}>
              <td className={`${td} font-mono`}>{s.name}</td><td className={td}>{s.os}</td>
              <td className={`${td} ${s.status === 'Running' ? 'text-emerald-700' : 'text-red-700'}`}>{s.status}</td>
              <td className={`${td} font-mono text-xs`}>{s.last_update || '—'}</td>
              <td className={td}>{s.distribution_node}</td><td className={`${td} font-mono`}>{s.domain}</td>
              <td className={td}>
                {Object.entries(s.categories || {}).map(([cat, n]) => (
                  <div key={cat} className="flex items-center gap-1 text-xs mb-1">
                    <span className="w-36">{cat}</span>
                    <input type="number" min={0} max={20} className={`${inputCls} w-16`} aria-label={`Max concurrent ${cat} on ${s.name}`} data-testid={`cat-${s.name}-${cat}`}
                      value={catEdit[`${s.name}.${cat}`] ?? n} onChange={(e) => setCatEdit({ ...catEdit, [`${s.name}.${cat}`]: e.target.value })} />
                    <Btn tone="secondary" testid={`cat-save-${s.name}-${cat}`} disabled={busy} onClick={() => act('set_category_max', { server: s.name, category: cat, max: Number(catEdit[`${s.name}.${cat}`] ?? n) })}>Save</Btn>
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </Grid>
        <div className="text-xs text-slate-500 mt-1">Current time (server): {new Date().toISOString().slice(0, 19)}Z</div>
      </Panel>

      <Panel title="Process Monitor — Process List">
        <Grid head={['Instance', 'Process', 'Type', 'Server', 'Run Control', 'Run Status', 'Distribution', 'User', 'Actions']}>
          {runs.map((r) => (
            <tr key={r.instance} data-testid={`ps-run-${r.instance}`} data-status={r.status}>
              <td className={`${td} font-mono`}>{r.instance}</td><td className={`${td} font-mono`}>{r.name}</td>
              <td className={td}>{r.process_type}</td><td className={td}>{r.server}</td>
              <td className={`${td} font-mono`}>{r.run_control}{r.recurrence ? ` (${r.recurrence})` : ''}{r.scheduled ? ' · scheduled' : ''}</td>
              <td className={`${td} font-medium ${STATUS_TONE[r.status] || ''}`}>{STATUS[r.status] || r.status}
                {(r.message || r.wait) && <div className="text-[11px] font-normal text-slate-500 max-w-[260px]">{r.message || r.wait}</div>}</td>
              <td className={td}>{DIST[r.distribution] || 'N/A'}</td><td className={td}>{r.oprid}</td>
              <td className={td}>
                <div className="flex flex-wrap gap-1">
                  <Btn tone="secondary" testid={`ps-log-${r.instance}`} disabled={busy} onClick={() => open(r.instance, 'view_message_log', 'Message Log')}>Message Log</Btn>
                  <Btn tone="secondary" testid={`ps-trace-${r.instance}`} disabled={busy} onClick={() => open(r.instance, 'view_trace', 'Trace')}>Trace</Btn>
                  {r.distribution && r.distribution !== 'N/A' && (
                    <Btn tone="secondary" testid={`ps-dist-${r.instance}`} disabled={busy} onClick={() => open(r.instance, 'view_distribution', 'Distribution')}>Distribution</Btn>
                  )}
                  {r.distribution === 'not_posted' && <Btn testid={`ps-resend-${r.instance}`} disabled={busy} onClick={() => act('resend_distribution', { instance: r.instance })}>Resend</Btn>}
                  {r.status === 'no_success' && <Btn testid={`ps-restart-${r.instance}`} disabled={busy} onClick={() => act('restart_request', { instance: r.instance })}>Restart Request</Btn>}
                  {r.status === 'queued' && !r.scheduled && <Btn tone="secondary" testid={`ps-hold-${r.instance}`} disabled={busy} onClick={() => act('hold_request', { instance: r.instance })}>Hold</Btn>}
                  {r.status === 'hold' && <Btn tone="secondary" testid={`ps-queue-${r.instance}`} disabled={busy} onClick={() => act('queue_request', { instance: r.instance })}>Queue</Btn>}
                  {['queued', 'hold', 'initiated', 'processing'].includes(r.status) && <Btn tone="secondary" testid={`ps-cancel-${r.instance}`} disabled={busy} onClick={() => act('cancel_process', { instance: r.instance })}>Cancel Request</Btn>}
                  <Btn tone="secondary" testid={`ps-delete-${r.instance}`} disabled={busy} onClick={() => act('delete_request', { instance: r.instance })}>Delete</Btn>
                </div>
              </td>
            </tr>
          ))}
          {runs.length === 0 && <tr><td className={td} colSpan={9}>No process requests.</td></tr>}
        </Grid>
        {detail && (
          <div className="mt-3 border border-slate-200 rounded bg-slate-50 p-2" data-testid="ps-detail">
            <div className="text-xs font-medium text-slate-700 mb-1">{detail.kind} — instance {detail.instance}</div>
            <pre className="text-xs whitespace-pre-wrap font-mono text-slate-800">{detail.lines.join('\n') || '(empty)'}</pre>
          </div>
        )}
      </Panel>

      <Panel title="Process Request — submit">
        <div className="flex flex-wrap gap-2 items-end text-sm">
          <label className="flex flex-col text-xs text-slate-500">Process
            <select className={inputCls} value={form.name} data-testid="ps-form-process" onChange={(e) => setForm({ ...form, name: e.target.value })}>
              {Object.keys(ops.definitions).map((n) => <option key={n}>{n}</option>)}
            </select></label>
          <label className="flex flex-col text-xs text-slate-500">Run Control ID
            <input className={inputCls} value={form.run_control} data-testid="ps-form-runcontrol" onChange={(e) => setForm({ ...form, run_control: e.target.value })} /></label>
          <label className="flex flex-col text-xs text-slate-500">Server Name
            <select className={inputCls} value={form.server} data-testid="ps-form-server" onChange={(e) => setForm({ ...form, server: e.target.value })}>
              {ops.servers.map((s) => <option key={s.name}>{s.name}</option>)}
            </select></label>
          <label className="flex flex-col text-xs text-slate-500">Output Type
            <select className={inputCls} value={form.output_type} onChange={(e) => setForm({ ...form, output_type: e.target.value })}>
              <option>Web</option><option>File</option></select></label>
          {form.output_type === 'File' && (
            <label className="flex flex-col text-xs text-slate-500">Output Destination
              <input className={inputCls} value={form.output_dest} onChange={(e) => setForm({ ...form, output_dest: e.target.value })} /></label>
          )}
          <label className="flex flex-col text-xs text-slate-500">Recurrence
            <select className={inputCls} value={form.recurrence} data-testid="ps-form-recurrence" onChange={(e) => setForm({ ...form, recurrence: e.target.value })}>
              <option value="">(none)</option>{ops.recurrences.map((r) => <option key={r.name}>{r.name}</option>)}
            </select></label>
          <Btn testid="ps-submit" disabled={busy} onClick={() => act('submit_process', form)}>Run</Btn>
        </div>
        <div className="text-xs text-slate-500 mt-2">Run controls on file: {ops.run_controls.map((r) => `${r.id} (${r.oprid}/${r.process}${Object.keys(r.params).length ? ': ' + Object.entries(r.params).map(([k, v]) => `${k}=${v}`).join(', ') : ''})`).join(' · ')}</div>
      </Panel>

      <Panel title="Run Control — save">
        <div className="flex flex-wrap gap-2 items-end">
          <label className="flex flex-col text-xs text-slate-500">Run Control ID
            <input className={inputCls} value={rc.id} data-testid="ps-rc-id" onChange={(e) => setRc({ ...rc, id: e.target.value })} /></label>
          <label className="flex flex-col text-xs text-slate-500">Parameters (KEY=value, comma separated)
            <input className={`${inputCls} w-72`} value={rc.params} data-testid="ps-rc-params" placeholder="LEDGER_GROUP=ACTUALS" onChange={(e) => setRc({ ...rc, params: e.target.value })} /></label>
          <Btn testid="ps-rc-save" disabled={busy || !rc.id} onClick={() => act('save_run_control', { id: rc.id, process: rc.process, params: parseParams(rc.params) })}>Save</Btn>
        </div>
      </Panel>

      <Panel title="Recurrence Definitions">
        <Grid head={['Name', 'Every (hours)', 'Start time', 'Active']}>
          {ops.recurrences.map((r) => <tr key={r.name}><td className={`${td} font-mono`}>{r.name}</td><td className={td}>{r.every_hours}</td><td className={td}>{r.start_time}</td><td className={td}>{r.active ? 'Yes' : 'No'}</td></tr>)}
        </Grid>
        <div className="flex flex-wrap gap-2 items-end mt-2">
          <input aria-label="NEW_RECURRENCE" className={inputCls} placeholder="NEW_RECURRENCE" value={rec.name} data-testid="ps-rec-name" onChange={(e) => setRec({ ...rec, name: e.target.value })} />
          <input aria-label="Repeat every (hours)" className={`${inputCls} w-24`} type="number" value={rec.every_hours} data-testid="ps-rec-hours" onChange={(e) => setRec({ ...rec, every_hours: e.target.value })} />
          <input aria-label="Start time" className={`${inputCls} w-24`} value={rec.start_time} onChange={(e) => setRec({ ...rec, start_time: e.target.value })} />
          <Btn testid="ps-rec-save" disabled={busy || !rec.name} onClick={() => act('save_recurrence', rec)}>Create recurrence</Btn>
        </div>
      </Panel>
    </div>
  )
}

// ───────────────────────────── Integration Broker ─────────────────────────────

function IntegrationBroker({ state, act, busy }) {
  const ib = state.ops.ib
  const [gwUrl, setGwUrl] = useState(ib.gateways[0]?.url || '')
  const [open, setOpen] = useState(null)
  const [pingMsg, setPingMsg] = useState('')
  const ping = async (node) => {
    const res = await act('ping_node', { node })
    setPingMsg(`${node}: ${res?.message || res?.error || ''}`)
  }
  const view = async (id) => {
    const res = await act('ib_view_message', { message: id })
    setOpen({ id, text: res?.message || res?.error || '' })
  }
  return (
    <div className="space-y-5">
      <Panel title="Integration Broker — Domain Status">
        <div className="text-sm" data-testid="ib-domain">Pub/Sub dispatchers: <strong className={ib.domain_active ? 'text-emerald-700' : 'text-red-700'}>{ib.domain_active ? 'Active' : 'Inactive'}</strong></div>
      </Panel>
      <Panel title="Gateways">
        {ib.gateways.map((g) => (
          <div key={g.id} className="text-sm space-y-2" data-testid={`ib-gw-${g.id}`}>
            <div>Gateway <strong>{g.id}</strong> — connectors loaded: <strong>{g.connectors_loaded ? 'Yes' : 'No'}</strong> — reachable and ready: <strong className={g.ok ? 'text-emerald-700' : 'text-red-700'}>{g.ok ? 'Yes' : 'No'}</strong></div>
            <div className="flex flex-wrap gap-2 items-center">
              <input aria-label="Gateway URL" className={`${inputCls} w-[34rem] max-w-full`} value={gwUrl} data-testid="ib-gw-url" onChange={(e) => setGwUrl(e.target.value)} />
              <Btn testid="ib-gw-save" disabled={busy} onClick={() => act('ib_gateway_url', { gateway: g.id, url: gwUrl })}>Save URL</Btn>
              <Btn testid="ib-gw-load" disabled={busy} onClick={() => act('ib_load_connectors', { gateway: g.id })}>Load Gateway Connectors</Btn>
            </div>
          </div>
        ))}
      </Panel>
      <Panel title="Node Definitions">
        <Grid head={['Node', 'Active node', 'Gateway', '']}>
          {ib.nodes.map((n) => (
            <tr key={n.name}><td className={`${td} font-mono`}>{n.name}</td><td className={td}>{n.active ? 'Yes' : 'No'}</td><td className={td}>{n.gateway_id}</td>
              <td className={td}><Btn testid={`ib-ping-${n.name}`} disabled={busy} onClick={() => ping(n.name)}>Ping Node</Btn></td></tr>
          ))}
        </Grid>
        {pingMsg && <div className="text-xs mt-2 text-slate-700" data-testid="ib-ping-result">{pingMsg}</div>}
      </Panel>
      <Panel title="Queue Status">
        <Grid head={['Queue', 'Ordered', 'Status', '']}>
          {ib.queues.map((q) => (
            <tr key={q.name} data-testid={`ib-queue-${q.name}`}><td className={`${td} font-mono`}>{q.name}</td><td className={td}>{q.ordered ? 'Yes' : 'No'}</td>
              <td className={td}>{q.status === 'run' ? 'Running' : 'Paused'}</td>
              <td className={td}>{q.status === 'run'
                ? <Btn tone="secondary" testid={`ib-queue-pause-${q.name}`} disabled={busy} onClick={() => act('ib_set_queue', { queue: q.name, status: 'pause' })}>Pause</Btn>
                : <Btn testid={`ib-queue-run-${q.name}`} disabled={busy} onClick={() => act('ib_set_queue', { queue: q.name, status: 'run' })}>Run</Btn>}</td></tr>
          ))}
        </Grid>
      </Panel>
      <Panel title="Routings">
        <Grid head={['Routing', 'Service operation', 'Sender', 'Receiver', 'Active', '']}>
          {ib.routings.map((r) => (
            <tr key={r.id} data-testid={`ib-routing-${r.id}`}><td className={`${td} font-mono text-xs`}>{r.id}</td><td className={td}>{r.service_op}</td><td className={td}>{r.sender}</td><td className={td}>{r.receiver}</td>
              <td className={td}>{r.active ? 'Yes' : 'No'}</td>
              <td className={td}><Btn tone={r.active ? 'secondary' : 'primary'} testid={`ib-routing-toggle-${r.id}`} disabled={busy} onClick={() => act('ib_set_routing', { routing: r.id, active: !r.active })}>{r.active ? 'Inactivate' : 'Activate'}</Btn></td></tr>
          ))}
        </Grid>
      </Panel>
      <Panel title="Service Operations Monitor — Operations">
        <Grid head={['Message', 'Service operation', 'Queue', 'From → To', 'Status', '']}>
          {ib.messages.map((m) => (
            <tr key={m.id} data-testid={`ib-msg-${m.id}`} data-status={m.status}><td className={`${td} font-mono`}>{m.id}</td><td className={td}>{m.service_op}</td><td className={td}>{m.queue}</td>
              <td className={td}>{m.sender} → {m.receiver}</td>
              <td className={`${td} capitalize ${m.status === 'done' ? 'text-emerald-700' : m.status === 'error' || m.status === 'timeout' ? 'text-red-700' : 'text-amber-700'}`}>{m.status}</td>
              <td className={td}><div className="flex gap-1 flex-wrap">
                <Btn tone="secondary" testid={`ib-view-${m.id}`} disabled={busy} onClick={() => view(m.id)}>Details</Btn>
                {['error', 'timeout', 'retry', 'edited'].includes(m.status) && <Btn testid={`ib-resubmit-${m.id}`} disabled={busy} onClick={() => act('ib_resubmit', { message: m.id })}>Resubmit</Btn>}
                {!['done', 'cancel'].includes(m.status) && <Btn tone="secondary" testid={`ib-cancel-${m.id}`} disabled={busy} onClick={() => act('ib_cancel', { message: m.id })}>Cancel</Btn>}
              </div></td></tr>
          ))}
          {ib.messages.length === 0 && <tr><td className={td} colSpan={6}>No service operations.</td></tr>}
        </Grid>
        {open && <div className="mt-2 text-xs bg-slate-50 border border-slate-200 rounded p-2" data-testid="ib-detail"><strong>{open.id}</strong>: {open.text}</div>}
      </Panel>
    </div>
  )
}

// ───────────────────────────── Security ─────────────────────────────

function Security({ state, act, busy }) {
  const ops = state.ops
  const [copy, setCopy] = useState({ permission_list: '', copy_from: 'FNPRCS1' })
  const [grp, setGrp] = useState({ permission_list: '', group: '' })
  const permIds = ops.permission_lists.map((p) => p.id)
  const rowsec = Object.keys(ops.rowsec_classes)
  return (
    <div className="space-y-5">
      <Panel title="User Profiles — Process Profile and Row Security">
        <Grid head={['User ID', 'Roles', 'Process Profile permission list', 'Row Security permission list']}>
          {ops.users.map((u) => (
            <tr key={u.oprid} data-testid={`sec-user-${u.oprid}`}>
              <td className={`${td} font-mono`}>{u.oprid}</td><td className={`${td} text-xs`}>{u.roles.join(', ')}</td>
              <td className={td}>
                <select aria-label={`Process profile for ${u.oprid}`} className={inputCls} value={u.process_profile} data-testid={`sec-pp-${u.oprid}`} disabled={busy}
                  onChange={(e) => act('set_user_permlist', { oprid: u.oprid, field: 'process_profile', permlist: e.target.value })}>
                  <option value="">(none)</option>{permIds.map((p) => <option key={p}>{p}</option>)}
                </select></td>
              <td className={td}>
                <select aria-label={`Row security for ${u.oprid}`} className={inputCls} value={u.rowsec} data-testid={`sec-rs-${u.oprid}`} disabled={busy}
                  onChange={(e) => act('set_user_permlist', { oprid: u.oprid, field: 'rowsec', permlist: e.target.value })}>
                  <option value="">(none)</option>{rowsec.map((p) => <option key={p}>{p}</option>)}
                </select></td>
            </tr>
          ))}
        </Grid>
        <div className="text-xs text-slate-500 mt-2">Row Security classes: {Object.entries(ops.rowsec_classes).map(([k, v]) => `${k} = ${v.depts === '*' ? 'all departments' : v.depts.join(', ')}`).join(' · ')}</div>
      </Panel>
      <Panel title="Permission Lists — process groups">
        <Grid head={['Permission list', 'Process groups', '']}>
          {ops.permission_lists.filter((p) => p.process_groups.length || /PRCS/.test(p.id)).map((p) => (
            <tr key={p.id}><td className={`${td} font-mono`}>{p.id}</td><td className={td}>{p.process_groups.join(', ') || '(none)'}</td><td className={td} /></tr>
          ))}
        </Grid>
        <div className="flex flex-wrap gap-2 items-end mt-3">
          <input aria-label="New permission list ID" className={inputCls} placeholder="New permission list ID" value={copy.permission_list} data-testid="sec-new-id" onChange={(e) => setCopy({ ...copy, permission_list: e.target.value })} />
          <select aria-label="Copy from permission list" className={inputCls} value={copy.copy_from} data-testid="sec-copy-from" onChange={(e) => setCopy({ ...copy, copy_from: e.target.value })}>
            {permIds.map((p) => <option key={p}>{p}</option>)}</select>
          <Btn testid="sec-copy" disabled={busy || !copy.permission_list} onClick={() => act('create_permission_list', copy)}>Save As (copy)</Btn>
        </div>
        <div className="flex flex-wrap gap-2 items-end mt-2">
          <select aria-label="Permission list" className={inputCls} value={grp.permission_list} data-testid="sec-grp-list" onChange={(e) => setGrp({ ...grp, permission_list: e.target.value })}>
            <option value="">Permission list…</option>{permIds.map((p) => <option key={p}>{p}</option>)}</select>
          <input aria-label="Process group (e.g. GLPOST)" className={inputCls} placeholder="Process group (e.g. GLPOST)" value={grp.group} data-testid="sec-grp" onChange={(e) => setGrp({ ...grp, group: e.target.value })} />
          <Btn testid="sec-grp-add" disabled={busy || !grp.permission_list || !grp.group} onClick={() => act('permlist_process_group', grp)}>Add process group</Btn>
          <Btn tone="secondary" disabled={busy || !grp.permission_list || !grp.group} onClick={() => act('permlist_process_group', { ...grp, remove: true })}>Remove</Btn>
        </div>
      </Panel>
    </div>
  )
}

// ───────────────────────────── PSADMIN ─────────────────────────────

function Psadmin({ state, act, busy }) {
  const doms = state.ops.domains
  const [edit, setEdit] = useState({})
  return (
    <div className="space-y-5">
      <Panel title="PSADMIN — Domain Status" actions={<Btn tone="secondary" testid="dom-refresh" disabled={busy} onClick={() => act('view_domain', { domain: 'all' })}>Refresh</Btn>}>
        {doms.map((d) => (
          <div key={d.id} className="mb-4 border border-slate-200 rounded p-2" data-testid={`dom-${d.id}`}>
            <div className="flex flex-wrap items-center gap-2 justify-between">
              <div className="text-sm"><strong className="font-mono">{d.id}</strong> — {d.label} — <span className={d.status === 'running' ? 'text-emerald-700' : 'text-red-700'}>{d.status === 'running' ? 'Running' : 'Down'}</span>
                {d.pending_restart && <span className="ml-2 text-amber-700 text-xs">saved settings differ from running settings: restart to apply</span>}</div>
              <div className="flex gap-1">
                <Btn testid={`dom-start-${d.id}`} disabled={busy} onClick={() => act('domain_admin', { domain: d.id, op: 'start' })}>Boot</Btn>
                <Btn tone="secondary" testid={`dom-stop-${d.id}`} disabled={busy} onClick={() => act('domain_admin', { domain: d.id, op: 'stop' })}>Shut down</Btn>
                <Btn tone="secondary" testid={`dom-restart-${d.id}`} disabled={busy} onClick={() => act('domain_admin', { domain: d.id, op: 'restart' })}>Restart</Btn>
              </div>
            </div>
            {Object.keys(d.cfg).length > 0 && (
              <Grid head={['Setting', 'Saved', 'Running', '']}>
                {Object.keys(d.cfg).map((k) => {
                  const key = `${d.id}.${k}`
                  return (
                    <tr key={k}><td className={`${td} font-mono`}>{k}</td>
                      <td className={td}><input aria-label={`${k} for ${d.id}`} className={`${inputCls} w-28`} data-testid={`dom-cfg-${d.id}-${k}`} value={edit[key] ?? d.cfg[k]} onChange={(e) => setEdit({ ...edit, [key]: e.target.value })} /></td>
                      <td className={`${td} font-mono`}>{String(d.running_cfg[k])}</td>
                      <td className={td}><Btn testid={`dom-save-${d.id}-${k}`} disabled={busy} onClick={() => act('domain_configure', { domain: d.id, key: k, value: edit[key] ?? d.cfg[k] })}>Save</Btn></td></tr>
                  )
                })}
              </Grid>
            )}
          </div>
        ))}
      </Panel>
    </div>
  )
}

// ───────────────────────────── Data setup + SQL ─────────────────────────────

function DataSetup({ state, act, busy }) {
  const ops = state.ops
  const [sc, setSc] = useState({ business_unit: 'EU001', record_group: '', setid: 'SHARE' })
  const [rn, setRn] = useState({})
  return (
    <div className="space-y-5">
      <Panel title="Business Units (GL)">
        <Grid head={['Business unit', 'Description', 'Default SetID']}>
          {Object.entries(ops.business_units).map(([k, v]) => <tr key={k}><td className={`${td} font-mono`}>{k}</td><td className={td}>{v.descr}</td><td className={td}>{v.default_setid}</td></tr>)}
        </Grid>
      </Panel>
      <Panel title="SetID Control (SET_CNTRL_REC)">
        <Grid head={['Set control value', 'Record group', 'SetID']}>
          {ops.set_control.map((r) => <tr key={`${r.business_unit}${r.record_group}`}><td className={`${td} font-mono`}>{r.business_unit}</td><td className={td}>{r.record_group}</td><td className={td}>{r.setid}</td></tr>)}
        </Grid>
        <div className="flex flex-wrap gap-2 items-end mt-2">
          <select aria-label="Business unit" className={inputCls} value={sc.business_unit} data-testid="sc-bu" onChange={(e) => setSc({ ...sc, business_unit: e.target.value })}>
            {Object.keys(ops.business_units).map((b) => <option key={b}>{b}</option>)}</select>
          <input aria-label="Record group" className={inputCls} placeholder="Record group" value={sc.record_group} data-testid="sc-rg" onChange={(e) => setSc({ ...sc, record_group: e.target.value })} />
          <select aria-label="SetID" className={inputCls} value={sc.setid} data-testid="sc-setid" onChange={(e) => setSc({ ...sc, setid: e.target.value })}>
            {ops.setids.map((s) => <option key={s}>{s}</option>)}</select>
          <Btn testid="sc-save" disabled={busy || !sc.record_group} onClick={() => act('set_set_control', sc)}>Save</Btn>
        </div>
      </Panel>
      <Panel title="Report Nodes (distribution)">
        {Object.entries(ops.report_nodes).map(([name, n]) => (
          <div key={name} className="flex flex-wrap gap-2 items-center text-sm" data-testid={`rn-${name}`}>
            <strong className="font-mono">{name}</strong> {n.protocol}://
            <input aria-label={`Host of ${name}`} className={`${inputCls} w-36`} value={rn[`${name}.host`] ?? n.host} data-testid={`rn-host-${name}`} onChange={(e) => setRn({ ...rn, [`${name}.host`]: e.target.value })} />:
            <input aria-label={`Port of ${name}`} className={`${inputCls} w-20`} value={rn[`${name}.port`] ?? n.port} data-testid={`rn-port-${name}`} onChange={(e) => setRn({ ...rn, [`${name}.port`]: e.target.value })} />
            <Btn testid={`rn-save-${name}`} disabled={busy} onClick={() => act('set_report_node', { name, host: rn[`${name}.host`] ?? n.host, port: rn[`${name}.port`] ?? n.port })}>Save</Btn>
          </div>
        ))}
      </Panel>
    </div>
  )
}

function SqlAndSearch({ act, busy, state }) {
  const [sql, setSql] = useState("SELECT PRCSINSTANCE, PRCSNAME, RUNSTATUS FROM PSPRCSRQST")
  const [out, setOut] = useState(null)
  const [q, setQ] = useState('')
  const [rows, setRows] = useState(null)
  const run = async () => {
    const res = await act('run_sql', { sql })
    setOut(res)
  }
  const search = async () => {
    const res = await act('search_job_data', { name: q })
    setRows(res?.ok ? { rows: res.rows, msg: res.message } : { rows: [], msg: res?.error || 'Search failed' })
  }
  return (
    <div className="space-y-5">
      <Panel title="SQL console (read-only SELECT)">
        <textarea aria-label="SQL query" className={`${inputCls} w-full font-mono text-xs`} rows={3} value={sql} data-testid="sql-input" onChange={(e) => setSql(e.target.value)} />
        <div className="mt-2"><Btn testid="sql-run" disabled={busy} onClick={run}>Run query</Btn></div>
        {out && (
          <div className="mt-2" data-testid="sql-result">
            {out.ok ? (
              <Grid head={out.columns}>{out.rows.map((r, i) => <tr key={i}>{out.columns.map((c) => <td key={c} className={`${td} font-mono text-xs`}>{String(r[c])}</td>)}</tr>)}</Grid>
            ) : <div className="text-sm text-red-700">{out.error}</div>}
          </div>
        )}
        <div className="text-xs text-slate-500 mt-2">Tables: PSPRCSRQST, PSSERVERSTAT, PS_MESSAGE_LOG, SET_CNTRL_REC, PS_BUS_UNIT_TBL_GL, PS_LED_GRP_TBL, PSOPRDEFN, PSROLEUSER, PSROLECLASS, PSQUEUEDEFN, PSMSGNODEDEFN, PSAPMSGPUBHDR.</div>
      </Panel>
      <Panel title={`Workforce Administration — Job Data search (signed in as ${state.summary?.current_oprid || 'PS'})`}>
        <div className="flex gap-2 items-end">
          <input aria-label="Name or department (optional)" className={inputCls} placeholder="Name or department (optional)" value={q} data-testid="job-q" onChange={(e) => setQ(e.target.value)} />
          <Btn testid="job-search" disabled={busy} onClick={search}>Search</Btn>
        </div>
        {rows && (
          <div className="mt-2" data-testid="job-results">
            <div className="text-xs text-slate-600 mb-1">{rows.msg}</div>
            {rows.rows.length > 0 && <Grid head={['Empl ID', 'Name', 'Department']}>{rows.rows.map((r) => <tr key={r.emplid}><td className={`${td} font-mono`}>{r.emplid}</td><td className={td}>{r.name}</td><td className={td}>{r.dept}</td></tr>)}</Grid>}
          </div>
        )}
      </Panel>
    </div>
  )
}

export const OPS_NAV = [
  { key: 'ops_prcs', label: 'Process Monitor' },
  { key: 'ops_ib', label: 'Integration Broker' },
  { key: 'ops_sec', label: 'Security Admin' },
  { key: 'ops_dom', label: 'PSADMIN Domains' },
  { key: 'ops_data', label: 'Data Setup' },
  { key: 'ops_sql', label: 'SQL & Job Data' },
  { key: 'ops_cli', label: 'PSADMIN Console' },
  { key: 'ops_db', label: 'Database & Repository' },
  { key: 'ops_apps', label: 'Query, nVision, Workflow' },
  { key: 'ops_auth', label: 'Authentication' },
]

export default function PeopleSoftOpsConsole({ section, state, act, busy, oprids = [] }) {
  const piaDown = state?.ops && !state.ops.pia_available
  const picker = (
    <div className="flex items-center gap-2 text-xs text-slate-600 mb-3">
      Signed in as <strong data-testid="ops-oprid">{state.summary?.current_oprid || 'PS'}</strong>
      <span>Sign in as</span>
      {(state.ops?.users?.length ? state.ops.users.map((u) => u.oprid) : oprids).map((o) => (
        <Btn key={o} tone="secondary" testid={`ops-signin-${o}`} disabled={busy} onClick={() => act('login', { oprid: o })}>{o}</Btn>
      ))}
    </div>
  )
  return (
    <div data-testid="ops-console">
      {piaDown && (
        <div className="mb-3 px-3 py-2 rounded border border-red-300 bg-red-50 text-sm text-red-800" role="alert" data-testid="pia-down">
          {state.ops.pia_error} PIA pages are unavailable until this is fixed; PSADMIN (Domains) and SQL still work.
        </div>
      )}
      {picker}
      {section === 'ops_prcs' && <ProcessMonitor state={state} act={act} busy={busy} />}
      {section === 'ops_ib' && <IntegrationBroker state={state} act={act} busy={busy} />}
      {section === 'ops_sec' && <Security state={state} act={act} busy={busy} />}
      {section === 'ops_dom' && <Psadmin state={state} act={act} busy={busy} />}
      {section === 'ops_data' && <DataSetup state={state} act={act} busy={busy} />}
      {section === 'ops_sql' && <SqlAndSearch state={state} act={act} busy={busy} />}
      {['ops_cli', 'ops_db', 'ops_apps', 'ops_auth'].includes(section) && <AdminPanels section={section} state={state} act={act} busy={busy} />}
    </div>
  )
}
