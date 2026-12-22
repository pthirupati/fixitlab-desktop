import { useEffect, useMemo, useState } from 'react'
import { Plus, Save, Trash2 } from 'lucide-react'

/** Grafana Alerting for a GRADED lab: alert rules (state, instances, rendered annotations, delivery), contact points (typed
 *  forms + Test), the notification policy tree (+ routing preview) and mute timings. Every edit is saved as the object's
 *  JSON model through `mon_graf_save`; what is displayed is what the grader reads. */

const STATE_CLASS = { Alerting: 'mon-badge-down', Error: 'mon-badge-down', Pending: 'mon-badge-warn', NoData: 'mon-badge-warn', Normal: 'mon-badge-up' }

function Badge({ state }) { return <span className={`mon-badge ${STATE_CLASS[state] || 'mon-badge-warn'}`}>{state}</span> }

function kvText(obj) { return Object.entries(obj || {}).map(([k, v]) => `${k}=${v}`).join('\n') }
function kvParse(text) {
  const out = {}
  String(text || '').split('\n').map((l) => l.trim()).filter(Boolean).forEach((l) => { const i = l.indexOf('='); if (i > 0) out[l.slice(0, i).trim()] = l.slice(i + 1).trim() })
  return out
}
const slug = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

/* ── alert rules ── */
function RuleForm({ rule, isNew, datasources, folders, run, busy, onClose }) {
  const [f, setF] = useState(() => ({
    title: rule.title || '', folder: rule.folder || 'Applications', group: rule.group || 'default', expr: rule.expr || '', datasource: rule.datasource || '',
    ttype: rule.threshold?.type || 'gt', tvalue: rule.threshold?.value ?? 0, for: rule.for || '5m', labels: kvText(rule.labels), annotations: kvText(rule.annotations),
    no_data_state: rule.no_data_state || 'NoData', exec_err_state: rule.exec_err_state || 'Error',
  }))
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }))
  const build = () => ({
    ...rule, uid: rule.uid || slug(f.title), title: f.title, folder: f.folder, group: f.group, expr: f.expr, ...(f.datasource ? { datasource: f.datasource } : { datasource: undefined }),
    threshold: { type: f.ttype, value: Number(f.tvalue) }, for: f.for, eval_interval: rule.eval_interval || '1m', labels: kvParse(f.labels), annotations: kvParse(f.annotations),
    no_data_state: f.no_data_state, exec_err_state: f.exec_err_state,
  })
  const save = async () => {
    const obj = build()
    const res = await run('mon_graf_save', { kind: 'alert_rule', json: JSON.stringify(obj), original: isNew ? undefined : rule.uid })
    if (res?.ok) onClose()
  }
  return (
    <div className="mon-card mb-3" data-testid="grule-form">
      <div className="mon-panel-title mb-2">{isNew ? 'New alert rule' : `Edit alert rule — ${rule.title}`}</div>
      <div className="grid sm:grid-cols-2 gap-2">
        <label className="text-xs text-[#8a93b2]">Name<input data-testid="grule-title" className="mon-input w-full" value={f.title} onChange={(e) => set('title', e.target.value)} /></label>
        <label className="text-xs text-[#8a93b2]">Data source
          <select data-testid="grule-ds" className="mon-input w-full" value={f.datasource} onChange={(e) => set('datasource', e.target.value)}>
            <option value="">(default)</option>{(datasources || []).map((d) => <option key={d.uid} value={d.uid}>{d.name}</option>)}
            {f.datasource && !(datasources || []).some((d) => d.uid === f.datasource) && <option value={f.datasource}>{f.datasource} (not found)</option>}
          </select></label>
        <label className="text-xs text-[#8a93b2]">Folder<input list="grule-folders" data-testid="grule-folder" className="mon-input w-full" value={f.folder} onChange={(e) => set('folder', e.target.value)} />
          <datalist id="grule-folders">{(folders || []).map((n) => <option key={n} value={n} />)}</datalist></label>
        <label className="text-xs text-[#8a93b2]">Evaluation group<input className="mon-input w-full" value={f.group} onChange={(e) => set('group', e.target.value)} /></label>
      </div>
      <label className="text-xs text-[#8a93b2] block mt-2">Query (PromQL)<textarea data-testid="grule-expr" rows={3} spellCheck={false} className="mon-input w-full font-mono text-xs" value={f.expr} onChange={(e) => set('expr', e.target.value)} /></label>
      <div className="flex gap-2 items-end mt-2 flex-wrap">
        <label className="text-xs text-[#8a93b2]">Condition
          <select data-testid="grule-ttype" className="mon-input block" value={f.ttype} onChange={(e) => set('ttype', e.target.value)}><option value="gt">IS ABOVE</option><option value="lt">IS BELOW</option></select></label>
        <label className="text-xs text-[#8a93b2]">Threshold<input data-testid="grule-tvalue" className="mon-input block !w-28" value={f.tvalue} onChange={(e) => set('tvalue', e.target.value)} /></label>
        <label className="text-xs text-[#8a93b2]">Pending period<input data-testid="grule-for" className="mon-input block !w-24" value={f.for} onChange={(e) => set('for', e.target.value)} /></label>
        <label className="text-xs text-[#8a93b2]">Alert state if no data
          <select data-testid="grule-nodata" className="mon-input block" value={f.no_data_state} onChange={(e) => set('no_data_state', e.target.value)}><option>NoData</option><option>Alerting</option><option>OK</option></select></label>
        <label className="text-xs text-[#8a93b2]">Alert state if execution error
          <select data-testid="grule-err" className="mon-input block" value={f.exec_err_state} onChange={(e) => set('exec_err_state', e.target.value)}><option>Error</option><option>Alerting</option><option>OK</option></select></label>
      </div>
      <div className="grid sm:grid-cols-2 gap-2 mt-2">
        <label className="text-xs text-[#8a93b2]">Labels (key=value per line)<textarea data-testid="grule-labels" rows={4} className="mon-input w-full font-mono text-xs" value={f.labels} onChange={(e) => set('labels', e.target.value)} /></label>
        <label className="text-xs text-[#8a93b2]">Annotations (key=value per line)<textarea data-testid="grule-annotations" rows={4} className="mon-input w-full font-mono text-xs" value={f.annotations} onChange={(e) => set('annotations', e.target.value)} /></label>
      </div>
      <div className="flex gap-2 mt-3">
        <button type="button" className="mon-btn-primary" disabled={busy || !f.title.trim()} data-testid="grule-save" onClick={save}><Save size={13} /> Save rule</button>
        {!isNew && <button type="button" className="mon-btn" disabled={busy} data-testid="grule-delete" onClick={async () => { const r = await run('mon_graf_delete', { kind: 'alert_rule', key: rule.uid }); if (r?.ok) onClose() }}><Trash2 size={13} /> Delete</button>}
        <button type="button" className="mon-btn" onClick={onClose}>Cancel</button>
      </div>
    </div>
  )
}

function RulesTab({ g, ev, run, busy }) {
  const [editing, setEditing] = useState(null)
  const folders = useMemo(() => [...new Set([...(g.dashboards || []).map((d) => d.folder || 'General'), ...(g.alert_rules || []).map((r) => r.folder), ...(g.folders || []).map((f) => f.title)].filter(Boolean))], [g])
  const rules = g.alert_rules || []
  const evs = ev?.rules || {}
  const counts = { Alerting: 0, Pending: 0, Normal: 0 }
  rules.forEach((r) => { const s = evs[r.uid]?.state; if (s === 'Alerting') counts.Alerting += 1; else if (s === 'Pending') counts.Pending += 1; else counts.Normal += 1 })
  return (
    <div data-testid="grules">
      <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
        <div className="flex gap-2"><span className="mon-badge mon-badge-down">{counts.Alerting} firing</span><span className="mon-badge mon-badge-warn">{counts.Pending} pending</span><span className="mon-badge mon-badge-up">{counts.Normal} normal / other</span></div>
        <button type="button" className="mon-btn-primary !text-xs flex items-center gap-1" data-testid="grule-new" onClick={() => setEditing({ rule: { labels: { severity: 'warning' }, annotations: { summary: '' } }, isNew: true })}><Plus size={13} /> New alert rule</button>
      </div>
      {editing && <RuleForm key={editing.rule.uid || 'new'} {...editing} datasources={g.datasources} folders={folders} run={run} busy={busy} onClose={() => setEditing(null)} />}
      <table className="mon-table"><thead><tr><th>State</th><th>Alert rule</th><th>Folder / group</th><th>For</th><th>Health</th><th /></tr></thead>
        <tbody>
          {rules.map((r) => {
            const v = evs[r.uid] || {}
            return (
              <FragmentRow key={r.uid}>
                <tr data-testid={`grule-${r.uid}`}>
                  <td><Badge state={v.state || 'Normal'} /></td><td className="font-mono">{r.title}<div className="mon-panel-sub font-mono">{r.expr} {r.threshold?.type === 'lt' ? '<' : '>'} {r.threshold?.value}</div></td>
                  <td>{r.folder} · {r.group || 'default'}</td><td>{r.for}</td>
                  <td className={v.health === 'error' ? 'text-[#ffb4b4]' : ''}>{v.health || 'ok'}{v.error ? <div className="text-[11px]">{v.error}</div> : null}</td>
                  <td><button type="button" className="mon-btn" data-testid={`grule-edit-${r.uid}`} onClick={() => setEditing({ rule: r, isNew: false })}>Edit</button></td>
                </tr>
                {(v.instances || []).map((i, n) => (
                  <tr key={n} data-testid={`grule-inst-${r.uid}`}><td /><td colSpan={5} className="text-xs">
                    <Badge state={i.state} /> <span className="font-mono text-[#8a93b2]">{Object.entries(i.labels).map(([k, x]) => `${k}=${x}`).join(' ')}</span>
                    {i.annotations && Object.entries(i.annotations).map(([k, x]) => <div key={k} className="text-[#d8def0]"><span className="text-[#8a93b2]">{k}:</span> {x}</div>)}
                    <div className="text-[#8a93b2]" data-testid={`grule-delivery-${r.uid}`}>{i.delivery?.state}: {i.delivery?.detail}</div></td></tr>
                ))}
              </FragmentRow>
            )
          })}
          {rules.length === 0 && <tr><td colSpan={6} className="mon-panel-sub text-center py-6">No alert rules in this lab. Use New alert rule.</td></tr>}
        </tbody></table>
    </div>
  )
}

function FragmentRow({ children }) { return <>{children}</> }

/* ── contact points ── */
const CP_FIELDS = {
  webhook: [['url', 'URL'], ['httpMethod', 'HTTP Method']], slack: [['url', 'Webhook URL'], ['recipient', 'Recipient']],
  email: [['addresses', 'Addresses (separated by ; or ,)']], pagerduty: [['integrationKey', 'Integration Key']],
}

function ContactForm({ cp, isNew, run, busy, onClose }) {
  const [name, setName] = useState(cp.name || '')
  const [type, setType] = useState(cp.type || 'webhook')
  const [settings, setSettings] = useState(cp.settings || {})
  const save = async () => {
    const res = await run('mon_graf_save', { kind: 'contact_point', json: JSON.stringify({ name, type, settings }), original: isNew ? undefined : cp.name })
    if (res?.ok) onClose()
  }
  return (
    <div className="mon-card mb-3" data-testid="gcp-form">
      <div className="mon-panel-title mb-2">{isNew ? 'New contact point' : `Edit contact point — ${cp.name}`}</div>
      <div className="grid sm:grid-cols-2 gap-2">
        <label className="text-xs text-[#8a93b2]">Name<input data-testid="gcp-name" className="mon-input w-full" value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="text-xs text-[#8a93b2]">Integration<select data-testid="gcp-type" className="mon-input w-full" value={type} onChange={(e) => { setType(e.target.value); setSettings({}) }}>{Object.keys(CP_FIELDS).map((t) => <option key={t}>{t}</option>)}</select></label>
        {CP_FIELDS[type].map(([k, label]) => (
          <label key={k} className="text-xs text-[#8a93b2] sm:col-span-2">{label}<input data-testid={`gcp-${k}`} className="mon-input w-full font-mono" value={settings[k] ?? ''} onChange={(e) => setSettings({ ...settings, [k]: e.target.value })} /></label>
        ))}
      </div>
      <div className="flex gap-2 mt-3">
        <button type="button" className="mon-btn-primary" disabled={busy || !name.trim()} data-testid="gcp-save" onClick={save}><Save size={13} /> Save contact point</button>
        {!isNew && <button type="button" className="mon-btn" disabled={busy} data-testid="gcp-delete" onClick={async () => { const r = await run('mon_graf_delete', { kind: 'contact_point', key: cp.name }); if (r?.ok) onClose() }}><Trash2 size={13} /> Delete</button>}
        <button type="button" className="mon-btn" onClick={onClose}>Cancel</button>
      </div>
    </div>
  )
}

function ContactsTab({ g, ev, run, busy }) {
  const [editing, setEditing] = useState(null)
  const [tests, setTests] = useState({})
  const test = async (name) => { const r = await run('mon_graf_test_contact_point', { name }); setTests((t) => ({ ...t, [name]: { ok: r?.success, message: r?.message || r?.error } })) }
  return (
    <div data-testid="gcps">
      <div className="flex justify-end mb-3"><button type="button" className="mon-btn-primary !text-xs flex items-center gap-1" data-testid="gcp-new" onClick={() => setEditing({ cp: { type: 'webhook', settings: {} }, isNew: true })}><Plus size={13} /> New contact point</button></div>
      {editing && <ContactForm key={editing.cp.name || 'new'} {...editing} run={run} busy={busy} onClose={() => setEditing(null)} />}
      <table className="mon-table"><thead><tr><th>Name</th><th>Type</th><th>Settings</th><th>Last test</th><th /></tr></thead><tbody>
        {(g.contact_points || []).map((c) => {
          const t = tests[c.name]
          return (
            <tr key={c.name} data-testid={`gcp-${c.name}`}>
              <td className="font-mono">{c.name}</td><td>{c.type}</td><td className="font-mono text-[11px] break-all">{Object.entries(c.settings || {}).map(([k, v]) => `${k}: ${v}`).join(' · ')}</td>
              <td data-testid={`gcp-result-${c.name}`}>{t ? <span className={t.ok ? 'text-[#56e0b0]' : 'text-[#ffb4b4]'}>{t.message}</span> : <span className="mon-panel-sub">not tested</span>}</td>
              <td className="whitespace-nowrap"><button type="button" className="mon-btn mr-1" disabled={busy} data-testid={`gcp-test-${c.name}`} onClick={() => test(c.name)}>Test</button>
                <button type="button" className="mon-btn" data-testid={`gcp-edit-${c.name}`} onClick={() => setEditing({ cp: c, isNew: false })}>Edit</button></td>
            </tr>
          )
        })}
      </tbody></table>
      {(ev?.contact_points && Object.values(ev.contact_points).some((c) => !c.ok)) && <p className="mon-panel-sub mt-2">Contact points that fail their test cannot deliver notifications.</p>}
    </div>
  )
}

/* ── notification policies ── */
function PolicyNode({ node, depth }) {
  const ms = [...(node.object_matchers || []).map(([k, op, v]) => `${k}${op}"${v}"`), ...(node.matchers || [])]
  return (
    <div style={{ marginLeft: depth * 18 }} className="border-l border-[#262a45] pl-3 py-1" data-testid="gpolicy-node">
      <div className="text-xs flex flex-wrap items-center gap-1.5">
        {depth === 0 ? <span className="mon-badge mon-badge-up">Default policy</span> : ms.length ? ms.map((m) => <span key={m} className="mon-badge mon-badge-warn font-mono">{m}</span>) : <span className="mon-badge mon-badge-warn">matches all</span>}
        <span className="text-[#8a93b2]">→</span><span className="font-mono text-[#d8def0]">{node.receiver || '(inherited)'}</span>
        {node.continue && <span className="mon-badge mon-badge-up">continue matching</span>}
        {(node.mute_time_intervals || []).map((m) => <span key={m} className="mon-badge mon-badge-down">mute: {m}</span>)}
        {node.group_by && <span className="mon-panel-sub">group by {node.group_by.join(', ')}</span>}
      </div>
      {(node.routes || []).map((r, i) => <PolicyNode key={i} node={r} depth={depth + 1} />)}
    </div>
  )
}

function PoliciesTab({ g, run, busy }) {
  const serverText = JSON.stringify(g.policy, null, 2)
  const [text, setText] = useState(serverText)
  const [labels, setLabels] = useState('severity=critical,team=db')
  const [out, setOut] = useState(null)
  useEffect(() => { setText(serverText) }, [serverText])
  const parse = () => Object.fromEntries(labels.split(',').map((s) => s.trim()).filter(Boolean).map((p) => [p.split('=')[0].trim(), p.slice(p.indexOf('=') + 1).trim()]))
  return (
    <div data-testid="gpolicies">
      <div className="mon-card mb-3"><PolicyNode node={g.policy || {}} depth={0} /></div>
      <div className="mon-card mb-3">
        <div className="mon-panel-title mb-2">Preview routing</div>
        <div className="flex gap-2"><input aria-label="Alert labels" data-testid="gpolicy-labels" className="mon-input flex-1 font-mono" value={labels} onChange={(e) => setLabels(e.target.value)} />
          <button type="button" className="mon-btn" disabled={busy} data-testid="gpolicy-preview" onClick={async () => { const r = await run('mon_graf_route_test', { labels: parse() }); setOut(r?.routes || null) }}>Preview routing</button></div>
        {out && <div className="mon-code mt-2" data-testid="gpolicy-result">{out.map((r, i) => <div key={i}>{r.receiver}{r.muted_by.length ? `  (muted by ${r.muted_by.join(', ')})` : ''}{r.missing_receiver ? '  (contact point missing)' : ''}</div>)}</div>}
      </div>
      <div className="mon-card">
        <div className="mon-panel-title mb-1">Edit policy tree (JSON)</div>
        <textarea aria-label="Notification policy JSON" data-testid="gpolicy-editor" rows={14} spellCheck={false} className="mon-input w-full font-mono !text-[12px]" value={text} onChange={(e) => setText(e.target.value)} />
        <button type="button" className="mon-btn-primary mt-2" disabled={busy || text === serverText} data-testid="gpolicy-save" onClick={() => run('mon_graf_save', { kind: 'policy', json: text })}><Save size={13} /> Save policy tree</button>
      </div>
    </div>
  )
}

/* ── mute timings ── */
function MuteTimingsTab({ g, run, busy }) {
  const timings = g.mute_timings || []
  const [sel, setSel] = useState('')
  const current = timings.find((t) => t.name === sel) || timings[0]
  const serverText = current ? JSON.stringify(current, null, 2) : JSON.stringify({ name: 'new-timing', time_intervals: [{ weekdays: ['saturday:sunday'] }] }, null, 2)
  const [text, setText] = useState(serverText)
  useEffect(() => { setText(serverText) }, [serverText])
  return (
    <div className="grid grid-cols-[200px_1fr] gap-3" data-testid="gmutes">
      <ul className="space-y-1">{timings.map((t) => <li key={t.name}><button type="button" className={`mon-tab w-full text-left ${current?.name === t.name ? 'mon-tab-active' : ''}`} data-testid={`gmute-${t.name}`} onClick={() => setSel(t.name)}>{t.name}</button></li>)}
        {timings.length === 0 && <li className="mon-panel-sub">No mute timings.</li>}</ul>
      <div>
        <textarea aria-label="Mute timing JSON" data-testid="gmute-editor" rows={12} spellCheck={false} className="mon-input w-full font-mono !text-[12px]" value={text} onChange={(e) => setText(e.target.value)} />
        <div className="flex gap-2 mt-2">
          <button type="button" className="mon-btn-primary" disabled={busy || text === serverText} data-testid="gmute-save" onClick={() => run('mon_graf_save', { kind: 'mute_timing', json: text, original: current?.name })}><Save size={13} /> Save mute timing</button>
          {current && <button type="button" className="mon-btn" disabled={busy} data-testid="gmute-delete" onClick={() => run('mon_graf_delete', { kind: 'mute_timing', key: current.name })}><Trash2 size={13} /> Delete</button>}
        </div>
      </div>
    </div>
  )
}

export default function GrafanaGradedAlerting({ g, ev, run, busy, child }) {
  const tab = child === 'Contact points' ? 'contacts' : child === 'Notification policies' ? 'policies' : child === 'Mute timings' ? 'mutes' : 'rules'
  const [local, setLocal] = useState(tab)
  useEffect(() => { setLocal(tab) }, [tab])
  const tabs = [['rules', 'Alert rules'], ['contacts', 'Contact points'], ['policies', 'Notification policies'], ['mutes', 'Mute timings']]
  return (
    <div data-testid="galerting">
      <div className="flex gap-1 mb-3 flex-wrap" role="tablist">
        {tabs.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={local === k} data-testid={`galert-tab-${k}`} className={`mon-tab ${local === k ? 'mon-tab-active' : ''}`} onClick={() => setLocal(k)}>{l}</button>)}
      </div>
      {local === 'rules' && <RulesTab g={g} ev={ev} run={run} busy={busy} />}
      {local === 'contacts' && <ContactsTab g={g} ev={ev} run={run} busy={busy} />}
      {local === 'policies' && <PoliciesTab g={g} run={run} busy={busy} />}
      {local === 'mutes' && <MuteTimingsTab g={g} run={run} busy={busy} />}
    </div>
  )
}
