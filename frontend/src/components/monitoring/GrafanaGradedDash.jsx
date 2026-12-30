import { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Folder, Pencil, Plus, RefreshCw, Save, Settings, Star, Trash2, X } from 'lucide-react'
import { pressable } from '../../utils/a11y'

/** Grafana dashboards, panels and library panels for a GRADED lab. Everything shown is derived from the lab's Grafana world
 *  (the same objects the grader reads) and every control writes the dashboard / library panel JSON model through
 *  `mon_graf_save`, exactly what Dashboard settings > JSON Model does in Grafana. No sample data, no cosmetic toasts. */

export const UNITS = ['short', 'none', 'percent', 'percentunit', 'bytes', 's', 'ms', 'reqps']
export const PANEL_TYPES = ['timeseries', 'stat', 'gauge', 'table', 'bargauge', 'barchart', 'piechart', 'heatmap', 'text']
const COLORS = { green: '#56e0b0', orange: '#f7913b', red: '#ff6b6b', yellow: '#f5c451', blue: '#5794f2', purple: '#b877d9' }
const PALETTE = ['#f7913b', '#5794f2', '#56e0b0', '#b877d9', '#f5c451', '#ff6b6b', '#8ab8ff', '#96d98d']

export function colorOf(name) { return COLORS[name] || name || '#8a93b2' }

function fmtAxis(v) {
  const a = Math.abs(v)
  if (a >= 1e9) return `${(v / 1e9).toFixed(1)}G`
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`
  if (a >= 1e3) return `${(v / 1e3).toFixed(1)}k`
  return String(Number(v.toFixed(3)))
}

export function FlatChart({ rows, height = 130 }) {
  const series = (rows || []).filter((r) => Number.isFinite(r.value))
  if (!series.length) return null
  const lo = Math.min(0, ...series.map((r) => r.value))
  const hi = Math.max(...series.map((r) => r.value), lo + 1e-9)
  const W = 420, H = height, padL = 40, padB = 16
  const y = (v) => 6 + (1 - (v - lo) / ((hi - lo) || 1)) * (H - 6 - padB)
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Time series, constant over the last 6 hours">
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={padL} x2={W - 4} y1={y(lo + (hi - lo) * f)} y2={y(lo + (hi - lo) * f)} stroke="#262a45" />
            <text x={padL - 4} y={y(lo + (hi - lo) * f) + 3} textAnchor="end" fontSize="9" fill="#8a93b2">{fmtAxis(lo + (hi - lo) * f)}</text>
          </g>
        ))}
        {['-6h', '-4h', '-2h', 'now'].map((t, i) => <text key={t} x={padL + (i / 3) * (W - padL - 4)} y={H - 3} textAnchor="middle" fontSize="9" fill="#8a93b2">{t}</text>)}
        {series.map((r, i) => <line key={i} x1={padL} x2={W - 4} y1={y(r.value)} y2={y(r.value)} stroke={PALETTE[i % PALETTE.length]} strokeWidth="1.6" />)}
      </svg>
      <div className="flex flex-wrap gap-x-3 gap-y-0.5 mt-1">
        {series.map((r, i) => (
          <span key={i} className="text-[10px] text-[#8a93b2] font-mono"><span style={{ color: PALETTE[i % PALETTE.length] }}>■</span> {legend(r.labels)} <span className="text-[#d8def0]">{r.display}</span></span>
        ))}
      </div>
    </div>
  )
}

function legend(labels) {
  const { __name__: n, ...rest } = labels || {}
  const body = Object.entries(rest).map(([k, v]) => `${k}="${v}"`).join(', ')
  return `${n || ''}${body ? `{${body}}` : ''}` || 'value'
}

/* One panel as the dashboard draws it. */
export function GPanel({ panel, ev, editable, onEdit, onRemove, onDuplicate }) {
  const type = panel.type || 'timeseries'
  const e = ev || {}
  return (
    <div className="mon-card !p-3" data-testid={`gpanel-${panel.id}`}>
      <div className="flex items-center justify-between gap-2 mb-2">
        <div className="mon-panel-title truncate" title={panel.title}>{panel.title}{panel.libraryPanel ? <span className="mon-badge mon-badge-warn ml-2">library</span> : null}</div>
        {editable && (
          <div className="flex gap-1 shrink-0">
            <button type="button" className="mon-btn !p-1.5" title="Edit panel" aria-label={`Edit panel ${panel.title}`} data-testid={`gpanel-edit-${panel.id}`} onClick={onEdit}><Pencil size={12} /></button>
            <button type="button" className="mon-btn !p-1.5" title="Duplicate panel" aria-label={`Duplicate panel ${panel.title}`} onClick={onDuplicate}>⧉</button>
            <button type="button" className="mon-btn !p-1.5" title="Remove panel" aria-label={`Remove panel ${panel.title}`} data-testid={`gpanel-remove-${panel.id}`} onClick={onRemove}><Trash2 size={12} /></button>
          </div>
        )}
      </div>
      {e.status === 'error' && <div className="text-xs text-[#ffb4b4] py-4" data-testid={`gpanel-${panel.id}-error`}>Panel error: {e.error}</div>}
      {e.status === 'no_data' && <div className="text-xs text-[#f5c451] py-6 text-center" data-testid={`gpanel-${panel.id}-empty`}>No data</div>}
      {e.status === 'ok' && type === 'text' && <div className="text-xs text-[#d8def0]">{panel.content || ''}</div>}
      {e.status === 'ok' && (type === 'stat' || type === 'gauge') && (
        <div className="py-3 text-center" data-testid={`gpanel-${panel.id}-value`}>
          <div className="text-3xl font-bold" style={{ color: colorOf(e.color) }}>{e.display}</div>
          {type === 'gauge' && <div className="mx-auto mt-2 h-1.5 w-2/3 rounded bg-[#1c2138]"><div className="h-1.5 rounded" style={{ width: `${Math.max(2, Math.min(100, (Number(e.value) || 0) * (panel.unit === 'percentunit' ? 100 : 1)))}%`, background: colorOf(e.color) }} /></div>}
          {e.series > 1 && <div className="mon-panel-sub mt-1">first of {e.series} series</div>}
        </div>
      )}
      {e.status === 'ok' && type === 'table' && (
        <table className="mon-table"><tbody>{(e.rows || []).map((r, i) => <tr key={i}><td className="font-mono">{legend(r.labels)}</td><td className="text-right" style={{ color: colorOf(r.color) }}>{r.display}</td></tr>)}</tbody></table>
      )}
      {e.status === 'ok' && type === 'bargauge' && (e.rows || []).map((r, i) => (
        <div key={i} className="mb-1"><div className="text-[10px] text-[#8a93b2] font-mono">{legend(r.labels)} · {r.display}</div><div className="h-2 rounded bg-[#1c2138]"><div className="h-2 rounded" style={{ width: `${Math.min(100, Math.abs(r.value) / (Math.max(...e.rows.map((x) => Math.abs(x.value))) || 1) * 100)}%`, background: colorOf(r.color) }} /></div></div>
      ))}
      {e.status === 'ok' && !['stat', 'gauge', 'table', 'bargauge', 'text'].includes(type) && <FlatChart rows={e.rows} />}
      {editable && <div className="text-[10px] text-[#8a93b2] font-mono mt-2 break-all" title="Query as sent to the datasource">{e.resolved || panel.expr || (panel.libraryPanel ? `library panel ${panel.libraryPanel.uid}` : '')}</div>}
    </div>
  )
}

/* ── panel editor ── */
function toObj(panel, lib) {
  const m = lib || panel
  return {
    id: panel.id, title: m.title || m.name || '', type: m.type || 'timeseries', datasource: typeof m.datasource === 'object' ? (m.datasource?.uid || '') : (m.datasource || ''),
    expr: m.expr || '', unit: m.unit || 'short', base_color: m.base_color || 'green', thresholds: (m.thresholds || []).map((t) => ({ ...t })),
    mappings: (m.mappings || []).map((x) => ({ ...x })),
  }
}

export function PanelEditor({ panel, dashboardUid, datasources, libraryPanel, run, busy, onClose, onApply, mode = 'dashboard' }) {
  const [f, setF] = useState(() => toObj(panel, libraryPanel))
  const [preview, setPreview] = useState(null)
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }))
  const model = () => {
    const out = { ...(mode === 'library' ? { uid: panel.uid, name: f.title } : { id: f.id }), title: f.title, type: f.type, expr: f.expr, unit: f.unit }
    if (mode === 'library') delete out.title
    if (f.datasource) out.datasource = f.datasource
    if (f.base_color && f.base_color !== 'green') out.base_color = f.base_color
    const steps = f.thresholds.filter((t) => String(t.value).trim() !== '')
    if (steps.length) out.thresholds = steps.map((t) => ({ value: Number(t.value), color: t.color }))
    const maps = f.mappings.filter((m) => String(m.value).trim() !== '')
    if (maps.length) out.mappings = maps.map((m) => ({ type: 'value', value: m.value, text: m.text }))
    if (panel.gridPos) out.gridPos = panel.gridPos
    return out
  }
  const doPreview = async () => {
    const res = await run('mon_graf_preview_panel', { dashboard_uid: dashboardUid, panel: JSON.stringify(model()) })
    setPreview(res?.eval || { status: 'error', error: res?.error || 'preview failed' })
  }
  return (
    <div className="mon-card mb-3" role="dialog" aria-label="Edit panel" data-testid="gpanel-editor">
      <div className="flex items-center justify-between mb-2"><span className="mon-panel-title">Edit panel — {panel.title || panel.name}</span>
        <button type="button" className="mon-btn !p-1.5" aria-label="Close panel editor" onClick={onClose}><X size={13} /></button></div>
      <div className="grid sm:grid-cols-2 gap-2">
        <label className="text-xs text-[#8a93b2]">Title<input data-testid="gpe-title" className="mon-input w-full" value={f.title} onChange={(e) => set('title', e.target.value)} /></label>
        <label className="text-xs text-[#8a93b2]">Visualization
          <select data-testid="gpe-type" className="mon-input w-full" value={f.type} onChange={(e) => set('type', e.target.value)}>{PANEL_TYPES.map((t) => <option key={t}>{t}</option>)}</select></label>
        <label className="text-xs text-[#8a93b2]">Data source
          <select data-testid="gpe-ds" className="mon-input w-full" value={f.datasource} onChange={(e) => set('datasource', e.target.value)}>
            <option value="">(default)</option>
            {(datasources || []).map((d) => <option key={d.uid} value={d.uid}>{d.name}</option>)}
            {f.datasource && !(datasources || []).some((d) => d.uid === f.datasource) && <option value={f.datasource}>{f.datasource} (not found)</option>}
          </select></label>
        <label className="text-xs text-[#8a93b2]">Unit
          <select data-testid="gpe-unit" className="mon-input w-full" value={f.unit} onChange={(e) => set('unit', e.target.value)}>{UNITS.map((u) => <option key={u}>{u}</option>)}</select></label>
      </div>
      <label className="text-xs text-[#8a93b2] block mt-2">Query (PromQL)
        <textarea data-testid="gpe-expr" rows={3} spellCheck={false} className="mon-input w-full font-mono text-xs" value={f.expr} onChange={(e) => set('expr', e.target.value)} /></label>
      <div className="mt-2">
        <div className="mon-panel-sub mb-1">Thresholds (steps upwards from the base colour)</div>
        <div className="flex items-center gap-2 mb-1"><span className="text-xs text-[#8a93b2] w-16">Base</span>
          <input aria-label="Base colour" data-testid="gpe-base" className="mon-input !w-28" value={f.base_color} onChange={(e) => set('base_color', e.target.value)} /></div>
        {f.thresholds.map((t, i) => (
          <div key={i} className="flex items-center gap-2 mb-1">
            <span className="text-xs text-[#8a93b2] w-16">From</span>
            <input aria-label={`Threshold ${i + 1} value`} data-testid={`gpe-thr-v-${i}`} className="mon-input !w-24" value={t.value} onChange={(e) => set('thresholds', f.thresholds.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
            <input aria-label={`Threshold ${i + 1} colour`} data-testid={`gpe-thr-c-${i}`} className="mon-input !w-28" value={t.color} onChange={(e) => set('thresholds', f.thresholds.map((x, j) => (j === i ? { ...x, color: e.target.value } : x)))} />
            <button type="button" className="mon-btn !p-1.5" aria-label={`Remove threshold ${i + 1}`} onClick={() => set('thresholds', f.thresholds.filter((_, j) => j !== i))}><Trash2 size={12} /></button>
          </div>
        ))}
        <button type="button" className="mon-btn" onClick={() => set('thresholds', [...f.thresholds, { value: '', color: 'red' }])}><Plus size={12} /> Add threshold</button>
      </div>
      <div className="mt-2">
        <div className="mon-panel-sub mb-1">Value mappings</div>
        {f.mappings.map((m, i) => (
          <div key={i} className="flex items-center gap-2 mb-1">
            <input aria-label={`Mapping ${i + 1} value`} data-testid={`gpe-map-v-${i}`} className="mon-input !w-24" value={m.value} onChange={(e) => set('mappings', f.mappings.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
            <span className="text-xs text-[#8a93b2]">→</span>
            <input aria-label={`Mapping ${i + 1} text`} data-testid={`gpe-map-t-${i}`} className="mon-input !w-32" value={m.text} onChange={(e) => set('mappings', f.mappings.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
            <button type="button" className="mon-btn !p-1.5" aria-label={`Remove mapping ${i + 1}`} onClick={() => set('mappings', f.mappings.filter((_, j) => j !== i))}><Trash2 size={12} /></button>
          </div>
        ))}
        <button type="button" className="mon-btn" onClick={() => set('mappings', [...f.mappings, { value: '', text: '' }])}><Plus size={12} /> Add mapping</button>
      </div>
      {preview && (
        <div className="mt-3" data-testid="gpe-preview">
          <GPanel panel={{ id: 'preview', title: 'Preview', type: f.type, unit: f.unit }} ev={preview} />
        </div>
      )}
      <div className="flex gap-2 mt-3">
        <button type="button" className="mon-btn" disabled={busy} data-testid="gpe-preview-run" onClick={doPreview}><RefreshCw size={12} /> Run query</button>
        <button type="button" className="mon-btn-primary" disabled={busy} data-testid="gpe-apply" onClick={() => onApply(model())}>Apply</button>
        <button type="button" className="mon-btn" onClick={onClose}>Discard</button>
      </div>
    </div>
  )
}

/* ── one dashboard ── */
function VariableBar({ dash, detail, run, busy }) {
  if (!(dash.templating || []).length) return null
  return (
    <div className="flex items-center gap-3 mb-3 flex-wrap" data-testid="gdash-variables">
      {dash.templating.map((v) => {
        const d = detail?.[v.name] || { options: [], selected: [], all: false }
        const value = d.all ? 'All' : (d.selected[0] || '')
        return (
          <label key={v.name} className="flex items-center gap-1.5 text-xs text-[#8a93b2]">
            {v.label || v.name}
            {v.multi ? (
              <select multiple aria-label={`Variable ${v.label || v.name}`} data-testid={`gvar-${v.name}`} disabled={busy} className="mon-input !py-1 !text-xs" size={Math.min(4, Math.max(2, d.options.length + (v.includeAll ? 1 : 0)))}
                value={d.all ? ['All'] : d.selected}
                onChange={(e) => { const vals = [...e.target.selectedOptions].map((o) => o.value); run('mon_graf_set_variable', { dashboard_uid: dash.uid, name: v.name, value: vals.length ? vals : ['All'] }) }}>
                {v.includeAll && <option value="All">All</option>}
                {d.options.map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : (
              <select aria-label={`Variable ${v.label || v.name}`} data-testid={`gvar-${v.name}`} disabled={busy} className="mon-input !py-1 !text-xs" value={value}
                onChange={(e) => run('mon_graf_set_variable', { dashboard_uid: dash.uid, name: v.name, value: e.target.value === 'All' ? ['All'] : e.target.value })}>
                {d.options.length === 0 && <option value="">(no options)</option>}
                {v.includeAll && <option value="All">All</option>}
                {d.options.map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            )}
          </label>
        )
      })}
    </div>
  )
}

export function DashboardPage({ g, ev, dash, run, busy, onRefresh, onBack, onPick }) {
  const dv = ev?.dashboards?.[dash.uid] || { panels: {}, variables: {}, annotations: {} }
  const [edit, setEdit] = useState(false)
  const [settings, setSettings] = useState(false)
  const [text, setText] = useState('')
  const [editing, setEditing] = useState(null)
  const [star, setStar] = useState(false)
  const serverText = JSON.stringify(dash, null, 2)
  useEffect(() => { setText(serverText) }, [serverText])
  const libs = g.library_panels || []
  const saveDash = (next) => run('mon_graf_save', { kind: 'dashboard', json: JSON.stringify(next), original: dash.uid })
  const nextId = () => Math.max(0, ...(dash.panels || []).map((p) => Number(p.id) || 0)) + 1
  const apply = async (model) => {
    const exists = (dash.panels || []).some((p) => p.id === model.id)
    const panels = exists ? dash.panels.map((p) => (p.id === model.id ? { ...model } : p)) : [...(dash.panels || []), model]
    const res = await saveDash({ ...dash, panels })
    if (res?.ok) setEditing(null)
  }
  const unlink = async (panel) => {
    const lib = libs.find((l) => l.uid === panel.libraryPanel?.uid)
    if (!lib) return
    const { uid: _u, name: _n, folder: _f, ...model } = lib
    await saveDash({ ...dash, panels: dash.panels.map((p) => (p.id === panel.id ? { ...model, id: panel.id, title: panel.title || lib.name, gridPos: panel.gridPos } : p)) })
    setEditing(null)
  }
  const anns = Object.entries(dv.annotations || {})
  return (
    <div data-testid="gdash-page">
      <div className="mon-card !p-3 mb-3">
        <div className="flex items-center gap-2 flex-wrap">
          <button type="button" className="mon-tab flex items-center gap-1" onClick={onBack}><ArrowLeft size={13} /> Back</button>
          <div className="min-w-0">
            <div className="text-lg font-semibold text-[#d8def0] flex items-center gap-2">{dash.title}
              <button type="button" aria-pressed={star} aria-label="Star dashboard" title="Star dashboard" className={`min-h-[32px] min-w-[32px] inline-flex items-center justify-center ${star ? 'text-[#f7913b]' : 'text-[#8a93b2]'}`} onClick={() => setStar((s) => !s)}><Star size={15} fill={star ? 'currentColor' : 'none'} /></button></div>
            <div className="text-[11px] text-[#8a93b2]">Folder: {dash.folder || 'General'} · UID: {dash.uid}</div>
          </div>
          <span className="flex-1" />
          <span className="mon-panel-sub" title="The time range is fixed in this lab">Last 6 hours</span>
          <button type="button" className="mon-tab !p-2" aria-label="Refresh dashboard" title="Refresh dashboard" data-testid="gdash-refresh" onClick={() => onRefresh?.()}><RefreshCw size={13} /></button>
          <button type="button" className={`mon-tab flex items-center gap-1 ${settings ? 'mon-tab-active' : ''}`} data-testid="gdash-settings" onClick={() => setSettings((s) => !s)}><Settings size={13} /> Settings</button>
          <button type="button" className={`mon-tab flex items-center gap-1 ${edit ? 'mon-tab-active' : ''}`} data-testid="gdash-edit" onClick={() => setEdit((e) => !e)}><Pencil size={13} /> {edit ? 'Exit edit' : 'Edit'}</button>
          {edit && <button type="button" className="mon-btn-primary !text-xs flex items-center gap-1" data-testid="gdash-add-panel" onClick={() => setEditing({ id: nextId(), title: 'New panel', type: 'timeseries', expr: 'up', unit: 'short' })}><Plus size={13} /> Add panel</button>}
        </div>
        <div className="flex items-center gap-2 mt-3 flex-wrap">
          {(g.dashboards || []).map((d) => <button key={d.uid} type="button" onClick={() => onPick(d.uid)} className={`mon-tab ${d.uid === dash.uid ? 'mon-tab-active' : ''}`}>{d.title}</button>)}
        </div>
      </div>
      {settings && (
        <div className="mon-card mb-3" data-testid="gdash-json">
          <div className="mon-panel-title mb-1">Dashboard settings — JSON Model</div>
          <textarea aria-label="Dashboard JSON model" data-testid="gdash-json-editor" rows={18} spellCheck={false} className="mon-input w-full font-mono !text-[12px]" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex gap-2 mt-2">
            <button type="button" className="mon-btn-primary" disabled={busy || text === serverText} data-testid="gdash-json-save" onClick={() => run('mon_graf_save', { kind: 'dashboard', json: text, original: dash.uid })}><Save size={13} /> Save changes</button>
            <button type="button" className="mon-btn" disabled={busy} data-testid="gdash-delete" onClick={async () => { const r = await run('mon_graf_delete', { kind: 'dashboard', key: dash.uid }); if (r?.ok) onBack() }}><Trash2 size={13} /> Delete dashboard</button>
          </div>
        </div>
      )}
      {editing && (
        editing.libraryPanel ? (
          <div className="mon-card mb-3" data-testid="gpanel-lib-note">
            <div className="mon-panel-title mb-1">{editing.title} is a library panel</div>
            <p className="mon-panel-sub mb-2">Its query and options live in the library panel <span className="font-mono">{editing.libraryPanel.uid}</span> and are shared by every dashboard that uses it: edit it under Dashboards &gt; Library panels. Unlinking makes this dashboard keep its own copy.</p>
            <div className="flex gap-2"><button type="button" className="mon-btn" disabled={busy} data-testid="gpanel-unlink" onClick={() => unlink(editing)}>Unlink library panel</button><button type="button" className="mon-btn" onClick={() => setEditing(null)}>Close</button></div>
          </div>
        ) : <PanelEditor panel={editing} dashboardUid={dash.uid} datasources={g.datasources} run={run} busy={busy} onClose={() => setEditing(null)} onApply={apply} />
      )}
      {anns.length > 0 && (
        <div className="mb-3 flex flex-wrap gap-2" data-testid="gdash-annotations">
          {anns.map(([name, a]) => (
            <span key={name} className={`mon-badge ${a.status === 'ok' ? 'mon-badge-up' : a.status === 'error' ? 'mon-badge-down' : 'mon-badge-warn'}`} title={a.error || (a.text || []).join('; ')}>
              Annotations · {name}: {a.status === 'ok' ? `${a.count} event${a.count === 1 ? '' : 's'} (${(a.text || []).join('; ')})` : a.status === 'error' ? `error: ${a.error}` : a.status === 'disabled' ? 'off' : 'no events'}
            </span>
          ))}
        </div>
      )}
      <VariableBar dash={dash} detail={dv.variables} run={run} busy={busy} />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {(dash.panels || []).map((p) => (
          <GPanel key={`${dash.uid}-${p.id}`} panel={p} ev={dv.panels?.[String(p.id)]} editable={edit}
            onEdit={() => setEditing(p)} onRemove={() => saveDash({ ...dash, panels: dash.panels.filter((x) => x.id !== p.id) })}
            onDuplicate={() => saveDash({ ...dash, panels: [...dash.panels, { ...p, id: nextId(), title: `${p.title} copy` }] })} />
        ))}
      </div>
      {(dash.panels || []).length === 0 && <div className="mon-card text-center mon-panel-sub py-8">This dashboard has no panels. Press Edit, then Add panel.</div>}
    </div>
  )
}

/* ── Browse: folders, dashboards and folder permissions ── */
function FolderAccess({ g, ev, folder, run, busy }) {
  const obj = (g.folders || []).find((f) => f.title === folder)
  const [kind, setKind] = useState('team')
  const [who, setWho] = useState('')
  const [perm, setPerm] = useState('View')
  if (!obj) return null
  const access = ev?.access?.[folder] || {}
  const entries = obj.permissions || []
  const save = (permissions) => run('mon_graf_save', { kind: 'folder', json: JSON.stringify({ ...obj, permissions }), original: obj.title })
  const options = kind === 'role' ? ['Viewer', 'Editor', 'Admin'] : kind === 'team' ? (g.teams || []).map((t) => t.name) : (g.users || []).map((u) => u.login)
  const label = (e) => (e.role ? `Role: ${e.role}` : e.team ? `Team: ${e.team}` : `User: ${e.user}`)
  return (
    <div className="mon-card mt-3" data-testid="gfolder-access">
      <div className="mon-panel-title mb-2">Permissions — {folder}</div>
      <table className="mon-table"><thead><tr><th>Who</th><th>Permission</th><th /></tr></thead><tbody>
        {entries.map((e, i) => (
          <tr key={i} data-testid={`gperm-${i}`}><td>{label(e)}</td><td>{e.permission}</td>
            <td><button type="button" className="mon-btn" disabled={busy} aria-label={`Remove ${label(e)}`} data-testid={`gperm-remove-${i}`} onClick={() => save(entries.filter((_, j) => j !== i))}>Remove</button></td></tr>
        ))}
        {entries.length === 0 && <tr><td colSpan={3} className="mon-panel-sub">No one but organisation admins can see this folder.</td></tr>}
      </tbody></table>
      <div className="flex gap-2 items-end mt-2 flex-wrap">
        <label className="text-xs text-[#8a93b2]">Add permission for
          <select aria-label="Permission target type" data-testid="gperm-kind" className="mon-input block" value={kind} onChange={(e) => { setKind(e.target.value); setWho('') }}><option value="role">Role</option><option value="team">Team</option><option value="user">User</option></select></label>
        <select aria-label="Permission target" data-testid="gperm-who" className="mon-input" value={who} onChange={(e) => setWho(e.target.value)}><option value="">Select…</option>{options.map((o) => <option key={o}>{o}</option>)}</select>
        <select aria-label="Permission level" data-testid="gperm-level" className="mon-input" value={perm} onChange={(e) => setPerm(e.target.value)}>{['View', 'Edit', 'Admin'].map((o) => <option key={o}>{o}</option>)}</select>
        <button type="button" className="mon-btn-primary" disabled={busy || !who} data-testid="gperm-add" onClick={() => save([...entries, { [kind]: who, permission: perm }])}>Add</button>
      </div>
      {(g.users || []).length > 0 && (
        <div className="mt-3">
          <div className="mon-panel-sub mb-1">Effective access (what each user can do in this folder)</div>
          <table className="mon-table"><tbody>
            {(g.users || []).map((u) => <tr key={u.login} data-testid={`gaccess-${u.login}`}><td className="font-mono">{u.login}</td><td>{u.role}</td><td>{access[u.login] || 'no access'}</td></tr>)}
          </tbody></table>
        </div>
      )}
    </div>
  )
}

export function BrowsePage({ g, ev, run, busy, onOpen }) {
  const [folder, setFolder] = useState('')
  const [creating, setCreating] = useState(false)
  const [nd, setNd] = useState({ title: '', folder: 'General' })
  const folders = useMemo(() => {
    const names = new Set([...(g.folders || []).map((f) => f.title), ...(g.dashboards || []).map((d) => d.folder || 'General')])
    return [...names].sort().map((n) => ({ name: n, count: (g.dashboards || []).filter((d) => (d.folder || 'General') === n).length }))
  }, [g.folders, g.dashboards])
  const rows = (g.dashboards || []).filter((d) => !folder || (d.folder || 'General') === folder)
  const create = async () => {
    const slug = nd.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
    const res = await run('mon_graf_save', { kind: 'dashboard', json: JSON.stringify({ uid: slug, title: nd.title, folder: nd.folder || 'General', tags: [], templating: [], panels: [] }) })
    if (res?.ok) { setCreating(false); setNd({ title: '', folder: 'General' }) }
  }
  return (
    <div className="grid grid-cols-1 lg:grid-cols-[200px_1fr] gap-4" data-testid="gbrowse">
      <div className="mon-card !p-2">
        <div className="mon-panel-sub px-2 py-1">Folders</div>
        <button type="button" className={`w-full text-left px-2 py-1.5 text-xs rounded hover:bg-white/5 ${!folder ? 'text-[#f7913b]' : 'text-[#d8def0]'}`} onClick={() => setFolder('')}>All dashboards</button>
        {folders.map((f) => (
          <button key={f.name} type="button" data-testid={`gfolder-${f.name}`} className={`w-full text-left px-2 py-1.5 text-xs rounded hover:bg-white/5 flex items-center gap-1 ${folder === f.name ? 'text-[#f7913b]' : 'text-[#d8def0]'}`} onClick={() => setFolder(f.name)}>
            <Folder size={12} /> {f.name} <span className="text-[#8a93b2]">({f.count})</span>
          </button>
        ))}
      </div>
      <div>
        <div className="flex items-center justify-between mb-3 gap-2 flex-wrap">
          <div className="mon-panel-title">Dashboards{folder ? ` — ${folder}` : ''}</div>
          <button type="button" className="mon-btn-primary !text-xs flex items-center gap-1" data-testid="gbrowse-new" onClick={() => setCreating((c) => !c)}><Plus size={13} /> New dashboard</button>
        </div>
        {creating && (
          <div className="mon-card mb-3 flex gap-2 items-end flex-wrap">
            <label className="text-xs text-[#8a93b2]">Title<input aria-label="New dashboard title" data-testid="gbrowse-title" className="mon-input block" value={nd.title} onChange={(e) => setNd({ ...nd, title: e.target.value })} /></label>
            <label className="text-xs text-[#8a93b2]">Folder<input aria-label="New dashboard folder" className="mon-input block" value={nd.folder} onChange={(e) => setNd({ ...nd, folder: e.target.value })} /></label>
            <button type="button" className="mon-btn-primary" disabled={busy || !nd.title.trim()} data-testid="gbrowse-create" onClick={create}>Create</button>
          </div>
        )}
        <table className="w-full text-sm"><thead><tr className="text-[#8a93b2] text-xs border-b border-[#262a45]"><th className="text-left py-2 px-2">Name</th><th className="text-left py-2">Folder</th><th className="text-left py-2">Tags</th></tr></thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d.uid} className="border-b border-[#262a45]/50 hover:bg-white/5 cursor-pointer" data-testid={`gdash-row-${d.uid}`} {...pressable(() => onOpen(d.uid), { role: null })}>
                <td className="py-2 px-2 text-[#f7913b]">{d.title}</td><td className="py-2 text-[#8a93b2]">{d.folder || 'General'}</td>
                <td className="py-2">{(d.tags || []).map((t) => <span key={t} className="mon-badge mon-badge-up mr-1 text-[9px]">{t}</span>)}</td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={3} className="py-6 text-center mon-panel-sub">No dashboards in this lab{folder ? ' folder' : ''}.</td></tr>}
          </tbody></table>
        {folder && <FolderAccess g={g} ev={ev} folder={folder} run={run} busy={busy} />}
      </div>
    </div>
  )
}

/* ── library panels ── */
export function LibraryPanelsPage({ g, ev, run, busy }) {
  const [editing, setEditing] = useState(null)
  const libs = g.library_panels || []
  const usedBy = (uid) => (g.dashboards || []).filter((d) => (d.panels || []).some((p) => p.libraryPanel?.uid === uid))
  const dashUid = (g.dashboards || [])[0]?.uid || ''
  return (
    <div data-testid="glib-page">
      {editing && (
        <PanelEditor mode="library" panel={editing} libraryPanel={{ ...editing, title: editing.name }} dashboardUid={dashUid} datasources={g.datasources} run={run} busy={busy}
          onClose={() => setEditing(null)} onApply={async (model) => { const res = await run('mon_graf_save', { kind: 'library_panel', json: JSON.stringify({ ...model, uid: editing.uid, name: model.name || editing.name }), original: editing.uid }); if (res?.ok) setEditing(null) }} />
      )}
      <div className="grid sm:grid-cols-2 gap-3">
        {libs.map((p) => {
          const dashes = usedBy(p.uid)
          const e = dashes.length ? ev?.dashboards?.[dashes[0].uid]?.panels?.[String((dashes[0].panels.find((x) => x.libraryPanel?.uid === p.uid) || {}).id)] : null
          return (
            <div key={p.uid} className="mon-card !p-3" data-testid={`glib-${p.uid}`}>
              <div className="font-medium text-sm">{p.name}</div>
              <div className="text-[10px] text-[#8a93b2] mt-1">{p.type} · {p.datasource || '(default)'} · used in {dashes.length} dashboard{dashes.length === 1 ? '' : 's'}: {dashes.map((d) => d.title).join(', ') || 'none'}</div>
              <div className="text-[10px] text-[#8a93b2] font-mono mt-1 break-all">{p.expr}</div>
              {e && <div className={`text-xs mt-1 ${e.status === 'ok' ? 'text-[#56e0b0]' : 'text-[#ffb4b4]'}`}>{e.status === 'ok' ? `reads ${e.display}` : `${e.status.replace('_', ' ')}${e.error ? `: ${e.error}` : ''}`}</div>}
              <div className="flex gap-2 mt-2"><button type="button" className="mon-btn" data-testid={`glib-edit-${p.uid}`} onClick={() => setEditing(p)}><Pencil size={12} /> Edit</button>
                <button type="button" className="mon-btn" disabled={busy || dashes.length > 0} title={dashes.length ? 'Still used by dashboards' : 'Delete'} onClick={() => run('mon_graf_delete', { kind: 'library_panel', key: p.uid })}><Trash2 size={12} /> Delete</button></div>
            </div>
          )
        })}
        {libs.length === 0 && <div className="mon-card mon-panel-sub text-center py-8 sm:col-span-2">This lab has no library panels.</div>}
      </div>
    </div>
  )
}
