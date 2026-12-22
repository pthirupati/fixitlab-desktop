import { useEffect, useState } from 'react'
import { Save, Trash2 } from 'lucide-react'

/** Grafana objects as the JSON model Grafana exposes: select an object, edit its JSON, save. Each kind shows what the
 *  backend evaluated for it (datasource test, panel results, rule state, contact point test, routing). */

const KINDS = [
  ['datasource', 'Data sources', 'datasources', 'uid'],
  ['dashboard', 'Dashboards', 'dashboards', 'uid'],
  ['alert_rule', 'Alert rules', 'alert_rules', 'uid'],
  ['contact_point', 'Contact points', 'contact_points', 'name'],
  ['policy', 'Notification policy', null, null],
  ['mute_timing', 'Mute timings', 'mute_timings', 'name'],
]

function Status({ ok, text }) {
  return <span className={`mon-badge ${ok ? 'mon-badge-up' : 'mon-badge-down'}`} title={text}>{ok ? 'OK' : 'error'}</span>
}

function Eval({ kind, item, ev, run, busy }) {
  if (!ev) return null
  if (kind === 'datasource') {
    const e = (ev.datasources || []).find((x) => x.uid === item.uid)
    return (
      <div className="mb-2" data-testid="mon-ds-eval">
        {e && <><Status ok={e.ok} text={e.message} /> <span className="mon-panel-sub" data-testid="mon-ds-message">{e.message}</span></>}
        <button type="button" className="mon-btn ml-2" disabled={busy} data-testid="mon-ds-test" onClick={() => run('mon_graf_test_datasource', { uid: item.uid })}>Save &amp; test</button>
      </div>
    )
  }
  if (kind === 'dashboard') {
    const d = ev.dashboards?.[item.uid]
    if (!d) return null
    return (
      <div className="mb-4" data-testid="mon-dash-eval">
        <table className="mon-table"><thead><tr><th>Panel</th><th>Result</th><th>Reads</th><th>Colour</th></tr></thead>
          <tbody>
            {(item.panels || []).map((p) => {
              const e = d.panels?.[String(p.id)] || {}
              return (
                <tr key={p.id} data-testid={`mon-panel-${item.uid}-${p.id}`}>
                  <td>{p.title}</td>
                  <td>{e.status === 'ok' ? <span className="mon-badge mon-badge-up">ok · {e.series} series</span> : <span className="mon-badge mon-badge-down">{String(e.status || '').replace('_', ' ')}</span>}
                    {e.error && <div className="mon-panel-sub text-[#ffb4b4]">{e.error}</div>}</td>
                  <td className="font-mono">{e.display || ''}</td>
                  <td>{e.color ? <span style={{ color: e.color }}>● {e.color}</span> : ''}</td>
                </tr>
              )
            })}
          </tbody></table>
        {Object.entries(d.variables || {}).length > 0 && (
          <div className="mt-2" data-testid="mon-variables">
            <div className="mon-panel-sub">Variables</div>
            {Object.entries(d.variables).map(([name, v]) => (
              <div key={name} className="flex items-center gap-2 mt-1">
                <span className="font-mono w-24">${name}</span>
                <span className="mon-panel-sub">options: {v.options.length ? v.options.join(', ') : 'none'}</span>
                <select aria-label={`Select ${name}`} data-testid={`mon-var-${name}`} className="mon-input !py-0.5 !text-xs" value={v.all ? 'All' : (v.selected[0] || '')}
                  onChange={(e) => run('mon_graf_set_variable', { dashboard_uid: item.uid, name, value: e.target.value === 'All' ? ['All'] : (item.templating.find((t) => t.name === name)?.multi ? [e.target.value] : e.target.value) })}>
                  {v.options.length === 0 && <option value="">(no options)</option>}
                  {(item.templating.find((t) => t.name === name)?.includeAll) && <option value="All">All</option>}
                  {v.options.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              </div>
            ))}
          </div>
        )}
      </div>
    )
  }
  if (kind === 'alert_rule') {
    const r = ev.rules?.[item.uid]
    if (!r) return null
    return (
      <div className="mb-2" data-testid="mon-rule-eval">
        <span className={`mon-badge ${r.state === 'Alerting' ? 'mon-badge-down' : r.state === 'Normal' ? 'mon-badge-up' : 'mon-badge-warn'}`} data-testid="mon-rule-state">{r.state}</span>
        {r.error && <span className="mon-panel-sub ml-2 text-[#ffb4b4]">{r.error}</span>}
        {(r.instances || []).map((i, n) => (
          <div key={n} className="mon-panel-sub mt-1" data-testid="mon-rule-instance">
            {i.state}: {Object.entries(i.labels).map(([k, v]) => `${k}=${v}`).join(' ')} → {i.delivery?.detail}
          </div>
        ))}
      </div>
    )
  }
  if (kind === 'contact_point') {
    const c = ev.contact_points?.[item.name]
    return (
      <div className="mb-2" data-testid="mon-cp-eval">
        {c && <><Status ok={c.ok} text={c.message} /> <span className="mon-panel-sub" data-testid="mon-cp-message">{c.message}</span></>}
        <button type="button" className="mon-btn ml-2" disabled={busy} data-testid="mon-cp-test" onClick={() => run('mon_graf_test_contact_point', { name: item.name })}>Test</button>
      </div>
    )
  }
  return null
}

function PolicyRoute({ run, busy }) {
  const [labels, setLabels] = useState('severity=critical,team=api')
  const [out, setOut] = useState(null)
  const parse = () => Object.fromEntries(labels.split(',').map((s) => s.trim()).filter(Boolean).map((p) => [p.split('=')[0].trim(), p.slice(p.indexOf('=') + 1).trim()]))
  return (
    <div className="mb-2">
      <div className="flex gap-2">
        <input aria-label="Alert labels" data-testid="mon-graf-route-labels" className="mon-input flex-1 font-mono" value={labels} onChange={(e) => setLabels(e.target.value)} />
        <button type="button" className="mon-btn" disabled={busy} data-testid="mon-graf-route-run"
          onClick={async () => { const r = await run('mon_graf_route_test', { labels: parse() }); setOut(r?.routes || null) }}>Preview routing</button>
      </div>
      {out && (
        <div className="mon-code mt-2" data-testid="mon-graf-route-result">
          {out.map((r, i) => <div key={i}>{r.receiver}{r.muted_by.length ? `  (muted by ${r.muted_by.join(', ')})` : ''}{r.missing_receiver ? '  (contact point missing)' : ''}</div>)}
        </div>
      )}
    </div>
  )
}

export default function MonitoringGrafanaObjects({ view, run, busy }) {
  const g = view.grafana || {}
  const [kind, setKind] = useState('datasource')
  const [key, setKey] = useState('')
  const [text, setText] = useState('')
  const meta = KINDS.find((k) => k[0] === kind)
  const items = meta[2] ? (g[meta[2]] || []) : []
  const current = kind === 'policy' ? g.policy : items.find((i) => i[meta[3]] === key) || items[0]
  const currentKey = kind === 'policy' ? 'policy' : current?.[meta[3]]
  const serverText = current ? JSON.stringify(current, null, 2) : ''
  useEffect(() => { setText(serverText) }, [serverText, kind, currentKey])
  const dirty = text !== serverText
  const save = () => run('mon_graf_save', { kind, json: text, original: kind === 'policy' ? undefined : currentKey })
  return (
    <div data-testid="mon-grafana-objects">
      <div className="flex flex-wrap gap-1 mb-2" role="tablist">
        {KINDS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={kind === k} data-testid={`mon-gkind-${k}`} className={`mon-tab ${kind === k ? 'mon-tab-active' : ''}`}
            onClick={() => { setKind(k); setKey('') }}>{label}</button>
        ))}
      </div>
      <div className="grid grid-cols-[220px_1fr] gap-3">
        <ul className="space-y-1" aria-label={`${meta[1]}`}>
          {kind === 'policy' ? <li className="mon-panel-sub">The notification policy tree</li> : items.map((i) => (
            <li key={i[meta[3]]}>
              <button type="button" data-testid={`mon-gobj-${i[meta[3]]}`} className={`mon-tab w-full text-left !text-[11px] ${i[meta[3]] === currentKey ? 'mon-tab-active' : ''}`}
                onClick={() => setKey(i[meta[3]])}>{i.title || i.name || i.uid}</button>
            </li>
          ))}
          {kind !== 'policy' && items.length === 0 && <li className="mon-panel-sub">None.</li>}
        </ul>
        <div>
          {kind === 'policy' && <PolicyRoute run={run} busy={busy} />}
          {current && kind !== 'policy' && <Eval kind={kind} item={current} ev={g.eval} run={run} busy={busy} />}
          <textarea aria-label={`${meta[1]} JSON model`} data-testid="mon-gobj-editor" className="mon-input w-full font-mono !text-[12px] leading-snug" rows={20} spellCheck={false}
            value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex items-center gap-2 mt-2">
            <button type="button" className="mon-btn" disabled={busy || !dirty} data-testid="mon-gobj-save" onClick={save}><Save size={13} /> Save {meta[1].toLowerCase().replace(/s$/, '')}</button>
            {kind !== 'policy' && current && (
              <button type="button" className="mon-btn" disabled={busy} data-testid="mon-gobj-delete" onClick={() => run('mon_graf_delete', { kind, key: currentKey })}><Trash2 size={13} /> Delete</button>
            )}
            {dirty && <span className="mon-panel-sub">Unsaved changes.</span>}
          </div>
        </div>
      </div>
    </div>
  )
}
