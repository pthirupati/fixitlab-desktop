import { useEffect, useMemo, useRef, useState } from 'react'
import { Play, Plus, Pencil, RefreshCw, Trash2, Bell, Clock, Send } from 'lucide-react'
import { awxApi } from '../../api/awx'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { Field, Check, Footer, inputCls, btnGhost } from './awxUi'
import { capLines } from '../../utils/capLines'
import { useTerminalKeys } from '../terminal/useTerminalKeys'
import { wordCompleter } from '../terminal/lineEditing'
import { mouseOnly } from '../../utils/a11y'

/* Controller pages for the graded AWX labs beyond projects/templates: workflows, notifications, schedules (with the lab clock), users, teams
   and access (RBAC), inventory sources and the control-node Terminal. Every control maps to one engine action. */

const fmt = (iso) => (iso ? iso.replace('T', ' ').replace('Z', ' UTC') : '—')

// ───────────────────────────── Schedules ─────────────────────────────

function ScheduleModal({ sched, inv, onClose, run, sessionId, busy }) {
  const [f, setF] = useState(() => ({
    name: sched?.name || '', template_id: sched?.template_id || (inv.job_templates || [])[0]?.id || '',
    rrule: sched?.rrule || 'DTSTART:20261026T020000Z RRULE:FREQ=DAILY;INTERVAL=1', extra_data: sched?.extra_data || '', enabled: sched ? !!sched.enabled : true,
  }))
  return (
    <SimModal light open onClose={onClose} width="max-w-2xl" title={sched ? `Edit schedule — ${sched.name}` : 'Create schedule'}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-sched-save" onSave={() => {
        run(() => awxApi.action(sessionId, 'schedule_save', { schedule_id: sched?.id, ...f, template_id: Number(f.template_id) }), 'Schedule saved').then((r) => { if (r?.ok) onClose() })
      }} />}>
      <Field label="Name"><input className={inputCls} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="awx-sched-name" /></Field>
      <Field label="Job template">
        <select className={inputCls} value={f.template_id} onChange={(e) => setF({ ...f, template_id: e.target.value })} data-testid="awx-sched-template">
          {(inv.job_templates || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
      </Field>
      <Field label="Rule (iCalendar)" hint="For example: DTSTART:20261026T020000Z RRULE:FREQ=DAILY;INTERVAL=1 — FREQ is MINUTELY, HOURLY, DAILY, WEEKLY or MONTHLY; BYDAY=MO,TU limits weekdays; BYHOUR sets the hour. UTC only.">
        <input className={`${inputCls} font-mono`} value={f.rrule} onChange={(e) => setF({ ...f, rrule: e.target.value })} data-testid="awx-sched-rrule" spellCheck={false} />
      </Field>
      <Field label="Extra data (YAML or JSON)" hint="Only applied when the job template prompts for variables on launch.">
        <textarea className={`${inputCls} font-mono h-20`} value={f.extra_data} onChange={(e) => setF({ ...f, extra_data: e.target.value })} data-testid="awx-sched-extra" spellCheck={false} />
      </Field>
      <Check label="Enabled" checked={f.enabled} onChange={(v) => setF({ ...f, enabled: v })} testId="awx-sched-enabled" />
    </SimModal>
  )
}

export function SchedulesView({ inv, run, busy, sessionId }) {
  const [edit, setEdit] = useState(null)
  const scheds = (inv.schedules || []).filter((s) => s.graded)
  const ranBy = (inv.jobs || []).filter((j) => j.launched_by?.type === 'schedule')
  const advance = (payload) => run(() => awxApi.action(sessionId, 'clock_advance', payload), 'Clock advanced')
  return (
    <div className="space-y-3" data-testid="awx-schedules">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">Schedules</h2>
        <button type="button" className="awx-btn-launch flex items-center gap-1" onClick={() => setEdit({})} data-testid="awx-sched-create"><Plus size={14} /> Create schedule</button>
      </div>
      <div className="awx-widget flex items-center gap-3 flex-wrap" data-testid="awx-clock">
        <Clock size={16} />
        <span className="text-sm">Lab clock: <span className="font-mono" data-testid="awx-clock-now">{fmt(inv.clock)}</span></span>
        <span className="text-[11px] text-slate-500">Schedules fire against this clock, which only moves when you advance it.</span>
        <span className="ml-auto flex gap-1">
          {[['+1 hour', { hours: 1 }, 'awx-clock-1h'], ['+1 day', { days: 1 }, 'awx-clock-1d'], ['+3 days', { days: 3 }, 'awx-clock-3d'], ['+7 days', { days: 7 }, 'awx-clock-7d']].map(([label, payload, id]) => (
            <button key={id} type="button" className={btnGhost} disabled={busy} data-testid={id} onClick={() => advance(payload)}>{label}</button>
          ))}
        </span>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Schedule', sortable: true },
        { key: 'template', label: 'Template', sortable: true },
        { key: 'rrule', label: 'Rule', render: (r) => <span className="font-mono text-[11px] break-all" data-testid={`awx-sched-${r.id}-rule`}>{r.rrule}{r.rrule_ok === false && <span className="block text-red-700">{r.rrule_error}</span>}</span> },
        { key: 'next_runs', label: 'Next runs (UTC)', render: (r) => <span className="text-[11px]" data-testid={`awx-sched-${r.id}-next`}>{(r.next_runs || []).map(fmt).join(' · ') || '—'}</span> },
        { key: 'enabled', label: 'State', render: (r) => <SimStatusBadge status={r.enabled ? 'success' : 'disabled'} label={r.enabled ? 'Enabled' : 'Disabled'} /> },
        { key: 'actions', label: '', render: (r) => (
          <div className="flex gap-1" {...mouseOnly((e) => e.stopPropagation())}>
            <button type="button" className={btnGhost} disabled={busy} data-testid={`awx-sched-${r.id}-toggle`} onClick={() => run(() => awxApi.action(sessionId, 'schedule_toggle', { schedule_id: r.id }), 'Schedule updated')}>{r.enabled ? 'Disable' : 'Enable'}</button>
            <button type="button" className={btnGhost} data-testid={`awx-sched-${r.id}-edit`} onClick={() => setEdit(r)}><Pencil size={12} /></button>
            <button type="button" className={btnGhost} disabled={busy} data-testid={`awx-sched-${r.id}-delete`} onClick={() => run(() => awxApi.action(sessionId, 'schedule_delete', { schedule_id: r.id }), 'Schedule deleted')}><Trash2 size={12} /></button>
          </div>
        ) },
      ]} rows={scheds} searchKeys={['name', 'template']} />
      <div className="awx-widget">
        <h3 className="font-semibold text-sm mb-2">Runs launched by schedules</h3>
        <table className="w-full text-xs" data-testid="awx-sched-runs">
          <thead><tr className="text-left uppercase text-slate-500"><th>Job</th><th>Template</th><th>Schedule</th><th>Started (lab clock)</th><th>Status</th><th>Extra variables</th></tr></thead>
          <tbody>
            {ranBy.map((j) => (
              <tr key={j.id} className="border-t border-slate-100"><td>#{j.id}</td><td>{j.name}</td><td>{j.launched_by.name}</td><td>{fmt(j.started)}</td><td><SimStatusBadge status={j.status} /></td>
                <td className="font-mono">{Object.keys(j.extra_vars || {}).length ? JSON.stringify(j.extra_vars) : '—'}{(j.ignored_fields || []).length > 0 && <span className="text-amber-700"> (ignored: {j.ignored_fields.join(', ')})</span>}</td></tr>
            ))}
            {!ranBy.length && <tr><td colSpan={6} className="text-slate-500 py-2">No scheduled run yet. Advance the clock past a schedule's next run.</td></tr>}
          </tbody>
        </table>
      </div>
      {edit && <ScheduleModal sched={edit.id ? edit : null} inv={inv} onClose={() => setEdit(null)} run={run} sessionId={sessionId} busy={busy} />}
    </div>
  )
}

// ───────────────────────────── Notifications ─────────────────────────────

const NOTIFY_FIELDS = {
  slack: [['token', 'Bot token', 'password'], ['channels', 'Channels (comma separated, start with #)', 'text']],
  email: [['host', 'SMTP host', 'text'], ['sender', 'Sender email', 'text'], ['recipients', 'Recipients (comma separated)', 'text']],
  webhook: [['url', 'Target URL', 'text'], ['http_method', 'HTTP method', 'text']],
}

function NotificationModal({ notif, onClose, run, sessionId, busy }) {
  const [name, setName] = useState(notif?.name || '')
  const [type, setType] = useState(notif?.type || 'slack')
  const [cfg, setCfg] = useState(() => {
    const c = { ...(notif?.config_public || {}) }
    for (const k of ['channels', 'recipients']) if (Array.isArray(c[k])) c[k] = c[k].join(', ')
    if (c.token === '$encrypted$') c.token = ''
    return c
  })
  return (
    <SimModal light open onClose={onClose} title={notif ? `Edit notification — ${notif.name}` : 'Create notification template'}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-notif-save" onSave={() => {
        const config = { ...cfg }
        if (type === 'slack' && !config.token) delete config.token   // blank keeps the stored token
        run(() => awxApi.action(sessionId, 'notification_save', { notification_id: notif?.id, name, type, config }), 'Notification template saved').then((r) => { if (r?.ok) onClose() })
      }} />}>
      <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} data-testid="awx-notif-name" /></Field>
      <Field label="Type">
        <select className={inputCls} value={type} disabled={!!notif} onChange={(e) => { setType(e.target.value); setCfg({}) }} data-testid="awx-notif-type">
          {Object.keys(NOTIFY_FIELDS).map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
      </Field>
      {NOTIFY_FIELDS[type].map(([key, label, kind]) => (
        <Field key={key} label={label} hint={key === 'token' && notif?.config_public?.token ? 'A token is stored. Leave blank to keep it.' : ''}>
          <input className={inputCls} type={kind} autoComplete="off" value={cfg[key] ?? ''} onChange={(e) => setCfg({ ...cfg, [key]: e.target.value })} data-testid={`awx-notif-${key}`} />
        </Field>
      ))}
    </SimModal>
  )
}

export function NotificationsView({ inv, run, busy, sessionId }) {
  const [edit, setEdit] = useState(null)
  const list = inv.notification_templates || []
  const attached = (id) => (inv.job_templates || []).flatMap((jt) => ['started', 'success', 'error'].filter((ev) => (jt.notifications?.[ev] || []).includes(id)).map((ev) => `${jt.name}: ${ev === 'error' ? 'failure' : ev}`))
  return (
    <div className="space-y-3" data-testid="awx-notifications">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold flex items-center gap-2"><Bell size={16} /> Notifications</h2>
        <button type="button" className="awx-btn-launch flex items-center gap-1" onClick={() => setEdit({})} data-testid="awx-notif-create"><Plus size={14} /> Create notification template</button>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'type', label: 'Type', sortable: true },
        { key: 'dest', label: 'Destination', render: (n) => ((n.config_public?.channels || n.config_public?.recipients || []).join?.(', ') || n.config_public?.url || n.config_public?.host || '—') },
        { key: 'problem', label: 'Delivery', render: (n) => (n.problem ? <span className="text-xs text-red-700" data-testid={`awx-notif-${n.id}-problem`}>Cannot deliver: {n.problem}</span> : <span className="text-xs text-emerald-700" data-testid={`awx-notif-${n.id}-ok`}>Ready</span>) },
        { key: 'attached', label: 'Used by', render: (n) => <span className="text-[11px]">{attached(n.id).join('; ') || 'no job template'}</span> },
        { key: 'actions', label: '', render: (n) => (
          <div className="flex gap-1" {...mouseOnly((e) => e.stopPropagation())}>
            <button type="button" className={`${btnGhost} flex items-center gap-1`} disabled={busy} data-testid={`awx-notif-${n.id}-test`} onClick={() => run(() => awxApi.action(sessionId, 'notification_test', { notification_id: n.id }), 'Test sent')}><Send size={11} /> Test</button>
            <button type="button" className={btnGhost} data-testid={`awx-notif-${n.id}-edit`} onClick={() => setEdit(n)}><Pencil size={12} /></button>
            <button type="button" className={btnGhost} disabled={busy} onClick={() => run(() => awxApi.action(sessionId, 'notification_delete', { notification_id: n.id }), 'Deleted')}><Trash2 size={12} /></button>
          </div>
        ) },
      ]} rows={list} searchKeys={['name', 'type']} />
      <div className="awx-widget">
        <h3 className="font-semibold text-sm mb-2">Delivery log</h3>
        <table className="w-full text-xs" data-testid="awx-notif-log">
          <thead><tr className="text-left uppercase text-slate-500"><th>Time</th><th>Notification</th><th>Event</th><th>Job</th><th>Result</th></tr></thead>
          <tbody>
            {(inv.notifications_sent || []).map((m) => (
              <tr key={m.id} className="border-t border-slate-100" data-testid={`awx-notif-log-${m.id}`}>
                <td>{fmt(m.time)}</td><td>{m.name} ({m.type})</td><td>{m.event}</td><td>{m.job_id ? `#${m.job_id}` : '—'}</td>
                <td>{m.status === 'successful' ? <span className="text-emerald-700">delivered: {m.subject}</span> : <span className="text-red-700">failed: {m.error}</span>}</td>
              </tr>
            ))}
            {!(inv.notifications_sent || []).length && <tr><td colSpan={5} className="text-slate-500 py-2">Nothing has been sent. Attach a notification to a job template (Job Templates, then Edit, then Notifications) and run it.</td></tr>}
          </tbody>
        </table>
      </div>
      {edit && <NotificationModal notif={edit.id ? edit : null} onClose={() => setEdit(null)} run={run} sessionId={sessionId} busy={busy} />}
    </div>
  )
}

// ───────────────────────────── Workflows ─────────────────────────────

function WorkflowModal({ wf, inv, onClose, run, sessionId, busy }) {
  const templates = inv.job_templates || []
  const [name, setName] = useState(wf?.name || '')
  const [nodes, setNodes] = useState(() => (wf?.nodes || [{ id: 'n1', template_id: templates[0]?.id || '', success: [], failure: [], always: [] }]).map((n) => ({ ...n })))
  const setNode = (i, patch) => setNodes(nodes.map((n, j) => (j === i ? { ...n, ...patch } : n)))
  const toggle = (i, kind, id) => setNode(i, { [kind]: nodes[i][kind].includes(id) ? nodes[i][kind].filter((x) => x !== id) : [...nodes[i][kind], id] })
  const nextId = () => { let k = nodes.length + 1; while (nodes.some((n) => n.id === `n${k}`)) k += 1; return `n${k}` }
  return (
    <SimModal light open onClose={onClose} width="max-w-5xl" title={wf ? `Edit workflow — ${wf.name}` : 'Create workflow template'}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-wf-save" onSave={() => {
        run(() => awxApi.action(sessionId, 'workflow_save', { workflow_id: wf?.id, name, nodes: nodes.map((n) => ({ ...n, template_id: Number(n.template_id) })) }), 'Workflow saved').then((r) => { if (r?.ok) onClose() })
      }} />}>
      <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} data-testid="awx-wf-name" /></Field>
      <div className="text-sm text-slate-700 mb-1">Nodes and links</div>
      <p className="text-[11px] text-slate-500 mb-2">A node with no incoming link starts the workflow. When a node finishes, AWX follows its Success links if it worked, its Failure links if it failed, and its Always links either way. A failure with no failure or always link fails the whole workflow.</p>
      <div className="space-y-2" data-testid="awx-wf-nodes">
        {nodes.map((n, i) => (
          <div key={i} className="border border-slate-200 rounded p-2 grid md:grid-cols-12 gap-2 items-start" data-testid={`awx-wf-node-${i}`}>
            <label className="text-xs md:col-span-2">Node id<input className={inputCls} value={n.id} onChange={(e) => setNode(i, { id: e.target.value })} data-testid={`awx-wf-node-${i}-id`} /></label>
            <label className="text-xs md:col-span-3">Job template
              <select className={inputCls} value={n.template_id} onChange={(e) => setNode(i, { template_id: Number(e.target.value) })} data-testid={`awx-wf-node-${i}-template`}>
                {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </label>
            {['success', 'failure', 'always'].map((kind) => (
              <div key={kind} className="text-xs md:col-span-2">
                <div className="capitalize">On {kind}</div>
                <div className="flex flex-wrap gap-2 mt-1">
                  {nodes.filter((o) => o.id !== n.id).map((o) => (
                    <label key={o.id} className="flex items-center gap-1">
                      <input type="checkbox" className="!w-3.5 !h-3.5 !p-0" style={{ appearance: 'auto', colorScheme: 'light', accentColor: '#EE0000' }} checked={n[kind].includes(o.id)} data-testid={`awx-wf-node-${i}-${kind}-${o.id}`} onChange={() => toggle(i, kind, o.id)} /> {o.id}
                    </label>
                  ))}
                  {nodes.length < 2 && <span className="text-slate-400">add another node</span>}
                </div>
              </div>
            ))}
            <button type="button" className={`${btnGhost} md:col-span-1`} disabled={nodes.length < 2} data-testid={`awx-wf-node-${i}-remove`}
              onClick={() => setNodes(nodes.filter((_, j) => j !== i).map((o) => ({ ...o, success: o.success.filter((x) => x !== n.id), failure: o.failure.filter((x) => x !== n.id), always: o.always.filter((x) => x !== n.id) })))}>Remove</button>
          </div>
        ))}
      </div>
      <button type="button" className={`${btnGhost} mt-2`} data-testid="awx-wf-add-node" onClick={() => setNodes([...nodes, { id: nextId(), template_id: templates[0]?.id || '', success: [], failure: [], always: [] }])}>+ Add node</button>
    </SimModal>
  )
}

export function WorkflowsView({ inv, run, busy, sessionId }) {
  const [edit, setEdit] = useState(null)
  const wfs = inv.workflows || []
  const runs = inv.workflow_jobs || []
  const tname = (id) => (inv.job_templates || []).find((t) => t.id === id)?.name || `template ${id}`
  return (
    <div className="space-y-3" data-testid="awx-workflows">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">Workflow Templates</h2>
        <button type="button" className="awx-btn-launch flex items-center gap-1" onClick={() => setEdit({})} data-testid="awx-wf-create"><Plus size={14} /> Create workflow template</button>
      </div>
      {wfs.map((wf) => (
        <div key={wf.id} className="awx-widget space-y-2" data-testid={`awx-wf-${wf.id}`}>
          <div className="flex justify-between items-center gap-2 flex-wrap">
            <div className="font-medium">{wf.name} <span className="text-xs text-slate-400">({wf.nodes.length} nodes)</span></div>
            <div className="flex gap-1">
              <button type="button" className="awx-btn-launch !text-xs flex items-center gap-1" disabled={busy} data-testid={`awx-wf-${wf.id}-launch`}
                onClick={() => run(() => awxApi.action(sessionId, 'workflow_launch', { workflow_id: wf.id }), 'Workflow launched')}><Play size={12} /> Launch</button>
              <button type="button" className={btnGhost} data-testid={`awx-wf-${wf.id}-edit`} onClick={() => setEdit(wf)}><Pencil size={12} /> Edit</button>
            </div>
          </div>
          <ul className="text-xs font-mono space-y-0.5" data-testid={`awx-wf-${wf.id}-graph`}>
            {wf.nodes.map((n) => (
              <li key={n.id}>{n.id} = {tname(n.template_id)}
                {['success', 'failure', 'always'].filter((k) => n[k].length).map((k) => <span key={k} className={k === 'failure' ? 'text-red-700' : k === 'always' ? 'text-slate-600' : 'text-emerald-700'}>{'  '}{k === 'failure' ? '✗' : k === 'always' ? '∗' : '✓'} {n[k].join(', ')}</span>)}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {!wfs.length && <div className="awx-widget text-sm text-slate-500">No workflow templates yet.</div>}
      <div className="awx-widget">
        <h3 className="font-semibold text-sm mb-2">Workflow runs</h3>
        <table className="w-full text-xs" data-testid="awx-wf-runs">
          <thead><tr className="text-left uppercase text-slate-500"><th>Run</th><th>Workflow</th><th>Status</th><th>Nodes (in the order they ran)</th></tr></thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.id} className="border-t border-slate-100" data-testid={`awx-wf-run-${r.id}`}>
                <td>#{r.id}</td><td>{r.name}</td><td><SimStatusBadge status={r.status} /></td>
                <td>{r.nodes.map((n) => <span key={n.node} className={`mr-3 ${n.status === 'successful' ? 'text-emerald-700' : 'text-red-700'}`}>{n.template}: {n.status}{n.job_id ? ` (job #${n.job_id})` : ''}</span>)}{r.not_run?.length > 0 && <span className="text-slate-400">not run: {r.not_run.join(', ')}</span>}</td>
              </tr>
            ))}
            {!runs.length && <tr><td colSpan={4} className="text-slate-500 py-2">Nothing has run yet.</td></tr>}
          </tbody>
        </table>
      </div>
      {edit && <WorkflowModal wf={edit.id ? edit : null} inv={inv} onClose={() => setEdit(null)} run={run} sessionId={sessionId} busy={busy} />}
    </div>
  )
}

// ───────────────────────────── Users, teams and access ─────────────────────────────

const RESOURCE_TYPES = [['job_template', 'Job template'], ['inventory', 'Inventory'], ['project', 'Project'], ['credential', 'Credential'], ['workflow', 'Workflow template']]
const ROLES = { job_template: ['admin', 'execute', 'read'], workflow: ['admin', 'execute', 'read'], inventory: ['admin', 'use', 'update', 'adhoc', 'read'], project: ['admin', 'use', 'update', 'read'], credential: ['admin', 'use', 'read'] }

export function AccessView({ inv, run, busy, sessionId, mode, onLaunched }) {
  const rb = inv.rbac || { users: [], teams: [], assignments: [] }
  const [g, setG] = useState({ principal_type: 'team', principal: '', resource_type: 'job_template', resource_id: '', role: 'execute' })
  const [newUser, setNewUser] = useState('')
  const options = useMemo(() => {
    const src = { job_template: inv.job_templates, inventory: inv.inventories, project: inv.projects, credential: inv.credentials, workflow: inv.workflows }[g.resource_type] || []
    return src.map((x) => ({ id: x.id, name: x.name }))
  }, [g.resource_type, inv])
  const rname = (a) => {
    const src = { job_template: inv.job_templates, inventory: inv.inventories, project: inv.projects, credential: inv.credentials, workflow: inv.workflows }[a.resource.type] || []
    return `${a.resource.type.replace('_', ' ')}: ${src.find((x) => x.id === a.resource.id)?.name || a.resource.id}`
  }
  const principals = g.principal_type === 'team' ? rb.teams.map((t) => t.name) : rb.users.map((u) => u.username)
  return (
    <div className="space-y-3" data-testid={`awx-access-${mode}`}>
      {mode === 'users' && (
        <>
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h2 className="text-lg font-semibold">Users</h2>
            <span className="flex gap-2">
              <input className="border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900" placeholder="new username" value={newUser} onChange={(e) => setNewUser(e.target.value)} data-testid="awx-user-name" aria-label="New username" />
              <button type="button" className="awx-btn-launch !text-xs" disabled={busy || !newUser.trim()} data-testid="awx-user-create" onClick={() => { run(() => awxApi.action(sessionId, 'user_save', { username: newUser.trim() }), 'User created'); setNewUser('') }}>Add user</button>
            </span>
          </div>
          <SimDataTable columns={[
            { key: 'username', label: 'Username', sortable: true }, { key: 'name', label: 'Name' },
            { key: 'is_superuser', label: 'System administrator', render: (u) => (u.is_superuser ? 'yes' : 'no') },
            { key: 'teams', label: 'Teams', render: (u) => rb.teams.filter((t) => (t.members || []).includes(u.username)).map((t) => t.name).join(', ') || '—' },
          ]} rows={rb.users} searchKeys={['username', 'name']} />
        </>
      )}
      {mode === 'teams' && (
        <>
          <h2 className="text-lg font-semibold">Teams</h2>
          {rb.teams.map((t) => (
            <div key={t.name} className="awx-widget" data-testid={`awx-team-${t.name}`}>
              <div className="font-medium mb-1">{t.name} <span className="text-xs text-slate-400">({t.organization})</span></div>
              <div className="flex flex-wrap items-center gap-2 text-sm">
                Members:
                {(t.members || []).map((m) => (
                  <span key={m} className="inline-flex items-center gap-1 border border-slate-200 rounded px-2 py-0.5 text-xs" data-testid={`awx-team-${t.name}-member-${m}`}>
                    {m}<button type="button" className="text-red-600" aria-label={`Remove ${m} from ${t.name}`} data-testid={`awx-team-${t.name}-remove-${m}`} disabled={busy}
                      onClick={() => run(() => awxApi.action(sessionId, 'team_member', { team: t.name, username: m, remove: true }), 'Member removed')}>×</button>
                  </span>
                ))}
                {!(t.members || []).length && <span className="text-slate-400 text-xs">none</span>}
                <select className="border border-slate-300 rounded px-1 py-0.5 text-xs bg-white" value="" data-testid={`awx-team-${t.name}-add`} aria-label={`Add a member to ${t.name}`} disabled={busy}
                  onChange={(e) => e.target.value && run(() => awxApi.action(sessionId, 'team_member', { team: t.name, username: e.target.value }), 'Member added')}>
                  <option value="">+ add member</option>
                  {rb.users.filter((u) => !(t.members || []).includes(u.username)).map((u) => <option key={u.username} value={u.username}>{u.username}</option>)}
                </select>
              </div>
            </div>
          ))}
        </>
      )}
      {mode === 'access' && (
        <>
          <h2 className="text-lg font-semibold">Access</h2>
          <div className="awx-widget">
            <h3 className="font-semibold text-sm mb-2">Role assignments</h3>
            <table className="w-full text-xs" data-testid="awx-roles-table">
              <thead><tr className="text-left uppercase text-slate-500"><th>Who</th><th>Role</th><th>On</th><th /></tr></thead>
              <tbody>
                {rb.assignments.map((a) => (
                  <tr key={a.id} className="border-t border-slate-100" data-testid={`awx-role-${a.id}`}>
                    <td>{a.principal.type} <b>{a.principal.name}</b></td><td className="font-mono">{a.role}</td><td>{rname(a)}</td>
                    <td className="text-right"><button type="button" className={btnGhost} disabled={busy} data-testid={`awx-role-${a.id}-revoke`} onClick={() => run(() => awxApi.action(sessionId, 'role_revoke', { assignment_id: a.id }), 'Role revoked')}>Revoke</button></td>
                  </tr>
                ))}
                {!rb.assignments.length && <tr><td colSpan={4} className="text-slate-500 py-2">No role assignments.</td></tr>}
              </tbody>
            </table>
            <div className="flex flex-wrap items-end gap-2 mt-3 text-xs" data-testid="awx-role-grant">
              <label>Who
                <span className="flex gap-1">
                  <select className="border border-slate-300 rounded px-1 py-1 bg-white" value={g.principal_type} data-testid="awx-grant-ptype" onChange={(e) => setG({ ...g, principal_type: e.target.value, principal: '' })}><option value="team">team</option><option value="user">user</option></select>
                  <select className="border border-slate-300 rounded px-1 py-1 bg-white" value={g.principal} data-testid="awx-grant-principal" onChange={(e) => setG({ ...g, principal: e.target.value })}><option value="">(choose)</option>{principals.map((p) => <option key={p}>{p}</option>)}</select>
                </span>
              </label>
              <label>On
                <span className="flex gap-1">
                  <select className="border border-slate-300 rounded px-1 py-1 bg-white" value={g.resource_type} data-testid="awx-grant-rtype" onChange={(e) => setG({ ...g, resource_type: e.target.value, resource_id: '', role: ROLES[e.target.value][1] || ROLES[e.target.value][0] })}>{RESOURCE_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
                  <select className="border border-slate-300 rounded px-1 py-1 bg-white" value={g.resource_id} data-testid="awx-grant-resource" onChange={(e) => setG({ ...g, resource_id: Number(e.target.value) })}><option value="">(choose)</option>{options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
                </span>
              </label>
              <label>Role
                <select className="border border-slate-300 rounded px-1 py-1 bg-white" value={g.role} data-testid="awx-grant-role" onChange={(e) => setG({ ...g, role: e.target.value })}>{(ROLES[g.resource_type] || []).map((r) => <option key={r}>{r}</option>)}</select>
              </label>
              <button type="button" className="awx-btn-launch !text-xs" disabled={busy || !g.principal || !g.resource_id} data-testid="awx-grant-save" onClick={() => run(() => awxApi.action(sessionId, 'role_grant', g), 'Role granted')}>Grant</button>
            </div>
          </div>
          <div className="awx-widget">
            <h3 className="font-semibold text-sm mb-1">Effective access (training view)</h3>
            <p className="text-[11px] text-slate-500 mb-2">What each user can do with each job template after teams and organisation roles are applied. Launch as lets you try it.</p>
            <table className="w-full text-xs" data-testid="awx-access-report">
              <thead><tr className="text-left uppercase text-slate-500"><th>User</th><th>Template</th><th>Role</th><th>Launch</th><th>Edit</th><th /></tr></thead>
              <tbody>
                {(inv.access_report || []).map((r) => (
                  <tr key={`${r.user}-${r.template}`} className="border-t border-slate-100" data-testid={`awx-access-${r.user}-${r.template.replace(/\s+/g, '-')}`}>
                    <td>{r.user}</td><td>{r.template}</td><td className="font-mono">{r.role}</td>
                    <td className={r.launch ? 'text-emerald-700' : 'text-slate-400'}>{r.launch ? 'yes' : 'no'}</td><td className={r.edit ? 'text-emerald-700' : 'text-slate-400'}>{r.edit ? 'yes' : 'no'}</td>
                    <td className="text-right"><button type="button" className={btnGhost} disabled={busy} data-testid={`awx-launchas-${r.user}-${r.template.replace(/\s+/g, '-')}`}
                      onClick={() => { const t = (inv.job_templates || []).find((x) => x.name === r.template); run(() => awxApi.action(sessionId, 'launch_as', { as_user: r.user, template_id: t.id }), `Launched as ${r.user}`).then((res) => { if (res?.job_id) onLaunched?.(res.job_id) }) }}>Launch as {r.user}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}

// ───────────────────────────── Inventory sources ─────────────────────────────

function SourceModal({ src, inv, cur, onClose, run, sessionId, busy }) {
  const [f, setF] = useState(() => ({ name: src?.name || '', project_id: src?.project_id || (inv.projects || [])[0]?.id || '', source_path: src?.source_path || 'inventory/hosts.ini',
    overwrite: !!src?.overwrite, overwrite_vars: !!src?.overwrite_vars, update_on_launch: !!src?.update_on_launch }))
  return (
    <SimModal light open onClose={onClose} title={src ? `Edit source — ${src.name}` : 'Add source'}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-source-save" onSave={() => {
        run(() => awxApi.action(sessionId, 'source_save', { inventory_id: cur.id, source_id: src?.id, ...f, project_id: Number(f.project_id) }), 'Source saved').then((r) => { if (r?.ok) onClose() })
      }} />}>
      <Field label="Name"><input className={inputCls} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="awx-source-name" /></Field>
      <Field label="Source">
        <select className={inputCls} disabled data-testid="awx-source-kind"><option>Sourced from a Project</option></select>
      </Field>
      <Field label="Project">
        <select className={inputCls} value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })} data-testid="awx-source-project">
          {(inv.projects || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </Field>
      <Field label="Inventory file" hint="Path inside the project: an INI or YAML inventory file."><input className={`${inputCls} font-mono`} value={f.source_path} onChange={(e) => setF({ ...f, source_path: e.target.value })} data-testid="awx-source-path" /></Field>
      <Check label="Overwrite: remove hosts and groups that are no longer in the file" checked={f.overwrite} onChange={(v) => setF({ ...f, overwrite: v })} testId="awx-source-overwrite" />
      <Check label="Overwrite variables: replace instead of merge" checked={f.overwrite_vars} onChange={(v) => setF({ ...f, overwrite_vars: v })} testId="awx-source-overwrite-vars" />
      <Check label="Update on launch: sync before every job that uses this inventory" checked={f.update_on_launch} onChange={(v) => setF({ ...f, update_on_launch: v })} testId="awx-source-update" />
    </SimModal>
  )
}

export function InventorySources({ inv, cur, run, busy, sessionId }) {
  const [edit, setEdit] = useState(null)
  const sources = cur.source_list || []
  return (
    <div className="awx-widget" data-testid="awx-sources">
      <div className="flex items-center justify-between gap-2 mb-2">
        <h3 className="font-semibold text-sm">Sources</h3>
        <button type="button" className="awx-btn-launch !text-xs flex items-center gap-1" data-testid="awx-source-create" onClick={() => setEdit({})}><Plus size={12} /> Add source</button>
      </div>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-[11px] uppercase text-slate-500"><th>Name</th><th>Project / file</th><th>Options</th><th>Status</th><th /></tr></thead>
        <tbody>
          {sources.map((s) => (
            <tr key={s.id} className="border-t border-slate-100" data-testid={`awx-source-${s.id}`}>
              <td className="py-1">{s.name}</td>
              <td className="font-mono text-xs">{(inv.projects || []).find((p) => p.id === s.project_id)?.name} : {s.source_path}</td>
              <td className="text-xs">{[s.overwrite && 'overwrite', s.overwrite_vars && 'overwrite vars', s.update_on_launch && 'update on launch'].filter(Boolean).join(', ') || '—'}</td>
              <td className="text-xs"><SimStatusBadge status={s.status === 'successful' ? 'success' : s.status === 'failed' ? 'failed' : 'disabled'} label={s.status} />
                {s.last_error && s.status === 'failed' && <div className="text-red-700 mt-1 max-w-sm" data-testid={`awx-source-${s.id}-error`}>{s.last_error}</div>}</td>
              <td className="text-right whitespace-nowrap">
                <button type="button" className={`${btnGhost} inline-flex items-center gap-1`} disabled={busy} data-testid={`awx-source-${s.id}-sync`} onClick={() => run(() => awxApi.action(sessionId, 'source_sync', { inventory_id: cur.id, source_id: s.id }), 'Inventory source synced')}><RefreshCw size={11} /> Sync</button>{' '}
                <button type="button" className={btnGhost} data-testid={`awx-source-${s.id}-edit`} onClick={() => setEdit(s)}><Pencil size={12} /></button>
              </td>
            </tr>
          ))}
          {!sources.length && <tr><td colSpan={5} className="text-slate-500 py-2">No sources: hosts here are static.</td></tr>}
        </tbody>
      </table>
      {edit && <SourceModal src={edit.id ? edit : null} inv={inv} cur={cur} onClose={() => setEdit(null)} run={run} sessionId={sessionId} busy={busy} />}
    </div>
  )
}

// ───────────────────────────── Terminal ─────────────────────────────

const EXAMPLES = ['help', 'ls', 'ansible-inventory --graph', 'ansible all -m ping', 'ansible webservers -b -m shell -a "id"', 'ansible-playbook --list-tasks site.yml']

const ANSI = /\x1b\[([0-9;]*)m/g
const COLORS = { 31: '#ff6b6b', 32: '#7ee787', 33: '#e3b341', 36: '#79c0ff', 90: '#8b949e' }

function Ansi({ text }) {
  const parts = []
  let last = 0
  let color = null
  let m
  ANSI.lastIndex = 0
  while ((m = ANSI.exec(text)) !== null) {
    if (m.index > last) parts.push([text.slice(last, m.index), color])
    const code = Number(m[1].split(';').pop() || 0)
    color = code === 0 ? null : (COLORS[code] || color)
    last = m.index + m[0].length
  }
  if (last < text.length) parts.push([text.slice(last), color])
  return parts.map(([t, c], i) => <span key={i} style={c ? { color: c } : undefined}>{t}</span>)
}

export function TerminalView({ sessionId, busy, refresh }) {
  const [lines, setLines] = useState([{ kind: 'info', text: 'Control node shell (training model). Type help. Runs use the project\'s synced checkout plus your working-tree changes.' }])
  const [prompt, setPrompt] = useState('runner@awx-control:~/project$')
  const [cmd, setCmd] = useState('')
  const [hist, setHist] = useState([])
  const [working, setWorking] = useState(false)
  const endRef = useRef(null)
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [lines])
  const submit = async (text) => {
    const line = text.trim()
    if (!line || working) return
    setLines((l) => capLines([...l, { kind: 'cmd', text: `${prompt} ${line}` }]))
    setHist((h) => [...h, line])
    setCmd('')
    setWorking(true)
    try {
      const r = await awxApi.action(sessionId, 'cli', { command: line })
      if (r?.lines?.some((x) => x.includes('\x1b[2J'))) setLines([])
      else if (r?.lines?.length) setLines((l) => capLines([...l, ...r.lines.join('\n').split('\n').map((t) => ({ kind: 'out', text: t }))]))
      if (r?.prompt) setPrompt(r.prompt)
      await refresh?.()      // a command can change nodes and the lab checklist: show it
      if (r && r.ok === false) setLines((l) => capLines([...l, { kind: 'err', text: r.error || 'The command could not run.' }]))
    } catch (e) {
      setLines((l) => capLines([...l, { kind: 'err', text: e?.response?.data?.error || 'The terminal could not reach the lab server.' }]))
    } finally {
      setWorking(false)
    }
  }
  const terminalKeys = useTerminalKeys({
    value: cmd,
    setValue: setCmd,
    history: hist,
    complete: wordCompleter(['ansible', 'ansible-playbook', 'ansible-inventory', 'ansible-vault', 'ansible-galaxy', 'ansible-doc', '--check', '--diff', '--limit', '--tags', 'clear']),
    onList: (found) => setLines((l) => capLines([...l, { kind: 'info', text: found.join('  ') }])),
    onCancel: (line) => setLines((l) => capLines([...l, { kind: 'cmd', text: `${prompt} ${line}^C` }])),
    onClear: () => setLines([]),
    onLines: async (pasted) => { for (const line of pasted) await submit(line) },
  })

  const onKey = (e) => {
    if (terminalKeys.onKeyDown(e)) return
    if (e.key === 'Enter') { e.preventDefault(); submit(cmd) }
  }
  return (
    <div className="space-y-2" data-testid="awx-terminal">
      <h2 className="text-lg font-semibold">Terminal</h2>
      <p className="text-xs text-slate-600">A model of the control node: ansible-playbook, ansible, ansible-inventory, ansible-vault, ansible-galaxy and ansible-doc against this lab's projects, inventories and credentials. It has no access to the managed hosts except through Ansible.</p>
      <div className="flex flex-wrap gap-1">
        {EXAMPLES.map((x) => <button key={x} type="button" className={`${btnGhost} font-mono`} onClick={() => setCmd(x)} data-testid={`awx-term-example-${x.split(' ')[0]}`}>{x}</button>)}
      </div>
      <div className="rounded border border-slate-700 bg-[#0d1117] text-[12px] leading-5 font-mono text-slate-200 h-[460px] overflow-auto p-3" data-testid="awx-term-output"
        {...mouseOnly(() => document.getElementById('awx-term-input')?.focus())} role="log" aria-live="polite">
        {lines.map((l, i) => (
          <div key={i} className={l.kind === 'cmd' ? 'text-white font-semibold' : l.kind === 'err' ? 'text-red-400' : l.kind === 'info' ? 'text-slate-400' : ''} style={{ whiteSpace: 'pre-wrap' }}>
            <Ansi text={l.text} />
          </div>
        ))}
        <div className="flex items-center gap-2">
          <span className="text-emerald-400 whitespace-nowrap">{prompt}</span>
          <input id="awx-term-input" className="flex-1 bg-transparent outline-none text-slate-100 min-w-0" value={cmd} onChange={(e) => setCmd(e.target.value)} onKeyDown={onKey} onPaste={terminalKeys.onPaste}
            disabled={working || busy} autoComplete="off" spellCheck={false} aria-label="Terminal command" data-testid="awx-term-input" autoFocus />
          {working && <span className="text-slate-500">running…</span>}
        </div>
        <div ref={endRef} />
      </div>
    </div>
  )
}
