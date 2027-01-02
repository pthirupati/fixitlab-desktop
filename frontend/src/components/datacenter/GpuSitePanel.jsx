import { useState } from 'react'

/**
 * Console for the platform and rack-scale dcgpu-* labs (backend dcgpu_site.py).
 *
 * MODELLED, not measured: there is no hardware behind this panel (see `hall.note`). It renders the engine's site snapshot and
 * builds the action form from `hall.actions` ({name, label, params:[{name, label, options?}]}), so the engine decides which
 * actions exist and words every refusal. No fix or inject shortcut exists.
 */

const OK = { color: '#047857' }
const BAD = { color: '#b91c1c' }
const WARN = { color: '#b45309' }
const MONO = { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: '0.75rem' }
const BOX = { border: '1px solid #d6d3d1', borderRadius: 8, padding: '8px 10px', background: '#fff', fontSize: 12 }
const STATUS = { ok: OK, warning: WARN, critical: BAD, off: WARN }

export default function GpuSitePanel({ hall, busy = false, call, onClose }) {
  const [name, setName] = useState('')
  const [values, setValues] = useState({})
  const [last, setLast] = useState(null)
  const [output, setOutput] = useState('')
  if (!hall) return null

  const forms = hall.actions || []
  const form = forms.find((f) => f.name === name) || forms[0]
  const valueOf = (p) => values[p.name] ?? (p.options ? p.options[0] : '')

  const send = async (e) => {
    e.preventDefault()
    const payload = Object.fromEntries(form.params.map((p) => [p.name, valueOf(p)]))
    const res = await call(form.name, payload)
    setLast({ action: form.label, ...(res || { ok: false, error: 'no response' }) })
    if (res?.output) setOutput(`${[form.label, payload.asset, payload.command].filter(Boolean).join(' ')}\n${res.output}`)
  }

  return (
    <section data-testid="gpu-site" className="dc-twin-panel dc-light-panel" style={{ minWidth: 0 }}>
      <div className="dc-twin-toolbar">
        <span className="dc-twin-title">AI site</span>
        <span className="dc-muted" data-testid="site-note" style={{ fontSize: '0.75rem' }}>{hall.note}</span>
        {onClose && <button type="button" className="dc-btn-outline dc-btn-xs" onClick={onClose} aria-label="Close AI site">Close</button>}
      </div>

      <div className="dc-drawer-label mt-2">Racks</div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {(hall.racks || []).map((r) => (
          <div key={r.id} data-testid={`site-rack-${r.id}`} style={BOX}>
            <strong>{r.id}</strong> <span className="dc-muted">{r.name}</span>
            <div style={r.over_power ? BAD : undefined}>load {r.load_kw} of {r.power_kw} kW (nameplate {r.nameplate_kw} kW){r.over_power ? ' OVER' : ''}</div>
            <div style={r.over_cooling ? BAD : undefined}>{r.cooling} cooling {r.cooling_kw} kW{r.over_cooling ? ' OVER' : ''}</div>
          </div>
        ))}
      </div>

      <div className="dc-drawer-label mt-2">Units</div>
      <div style={{ maxHeight: 220, overflow: 'auto' }}>
        {(hall.assets || []).map((a) => (
          <div key={a.id} data-testid={`site-asset-${a.id}`} data-status={a.status} style={{ fontSize: 12, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <strong style={MONO}>{a.id}</strong>
            <span className="dc-muted">{a.model} · {a.rack} U{a.u}{a.bmc ? ` · ${a.bmc}` : ''}</span>
            <span style={STATUS[a.status]}>{a.status}</span>
            <span>power {a.power} · {a.sched}</span>
            {a.gpus > 0 && <span>GPUs {a.gpus_ok}/{a.gpus} · max {a.max_temp_c} C · {a.kw} kW</span>}
            {a.problems.length > 0 && <span style={WARN}>{a.problems.join('; ')}</span>}
          </div>
        ))}
      </div>

      <div className="dc-drawer-label mt-2">Alerts</div>
      {(hall.alerts || []).length === 0 && <p className="dc-muted" data-testid="site-no-alerts">No active alerts.</p>}
      {(hall.alerts || []).map((x, i) => (
        <div key={i} data-testid="site-alert" style={{ fontSize: 12 }}>
          <span style={x.severity === 'critical' ? BAD : WARN}>{x.severity}</span> {x.asset}: {x.text}
        </div>
      ))}

      <div className="dc-drawer-label mt-2">Jobs</div>
      {(hall.jobs || []).map((j) => (
        <div key={j.id} data-testid={`site-job-${j.id}`} data-state={j.state} style={{ fontSize: 12, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <strong style={MONO}>{j.id}</strong> {j.name}
          <span style={j.state === 'RUNNING' ? OK : j.state === 'FAILED' ? BAD : WARN}>{j.state}</span>
          <span className="dc-muted">{j.gpus} GPUs{j.assets.length ? ` on ${j.assets.join(', ')}` : ''} · throughput {j.throughput}</span>
          {j.reason && <span style={BAD}>{j.reason}</span>}
        </div>
      ))}

      <div className="dc-drawer-label mt-2">Action</div>
      {form && (
        <form onSubmit={send} style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <select className="dc-input" aria-label="Action" data-testid="site-action" value={form.name} onChange={(e) => setName(e.target.value)}>
            {forms.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
          </select>
          {form.params.map((p) => (p.options ? (
            <select key={p.name} className="dc-input" aria-label={p.label} value={valueOf(p)} onChange={(e) => setValues({ ...values, [p.name]: e.target.value })}>
              {p.options.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          ) : (
            <input key={p.name} className="dc-input" aria-label={p.label} placeholder={p.label} value={valueOf(p)}
              style={p.name === 'command' ? { ...MONO, minWidth: 320 } : undefined} onChange={(e) => setValues({ ...values, [p.name]: e.target.value })} />
          )))}
          <button type="submit" className="dc-btn-primary dc-btn-xs" data-testid="site-send" disabled={busy}>Run</button>
        </form>
      )}
      {last && (
        <div data-testid="site-result" data-ok={last.ok === false ? 'false' : 'true'} role="status" style={{ ...BOX, marginTop: 6 }}>
          <strong style={last.ok === false ? BAD : OK}>{last.ok === false ? 'Refused' : 'Done'}</strong> {last.action}: {last.ok === false ? last.error : last.message}
        </div>
      )}
      {output && <pre data-testid="site-output" style={{ ...MONO, ...BOX, marginTop: 6, maxHeight: 260, overflow: 'auto', whiteSpace: 'pre' }}>{output}</pre>}

      <div className="dc-drawer-label mt-2">CMDB changes</div>
      <div style={{ maxHeight: 140, overflow: 'auto' }}>
        {(hall.cmdb_changes || []).length === 0 && <p className="dc-muted">No changes recorded yet.</p>}
        {(hall.cmdb_changes || []).map((c, i) => (
          <div key={i} data-testid="site-change" style={MONO}>{c.serial} {c.kind} {c.asset} {c.field}: {c.from || '-'} -&gt; {c.to}</div>
        ))}
      </div>
      <p className="dc-muted" style={{ fontSize: '0.75rem' }}>Spares: {Object.entries(hall.spares || {}).map(([k, v]) => `${k} ${v}`).join(', ') || 'none'}</p>
    </section>
  )
}
