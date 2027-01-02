import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronRight, RefreshCw, Terminal as TermIcon } from 'lucide-react'
import { useOS } from '../../store'
import { Dialog } from '../../ui'
import { mouseOnly, pressable, treeRow } from '../../../../../utils/a11y'

/**
 * A generic, spec-driven management console (the left tree / list / Actions-pane layout of an MMC snap-in) for GRADED
 * Windows labs. Every list is the output of a real cmdlet run on the lab's server model (`labQuery`), and every action
 * is a real command sent through the same console the learner can type into (`labCommand`). Nothing is kept on the
 * client, so the console and the grader always look at the same machine. The last command is shown at the bottom.
 */

export const q = (s) => `'${String(s ?? '').replace(/'/g, "''")}'`

function cell(v) {
  if (v == null) return ''
  if (Array.isArray(v)) return v.map((x) => (typeof x === 'object' && x ? (x.Name || x.name || x.KeyProtectorType || JSON.stringify(x)) : String(x))).join(', ')
  if (typeof v === 'boolean') return v ? 'True' : 'False'
  if (typeof v === 'object') return Object.entries(v).filter(([k]) => !k.startsWith('_')).map(([k, x]) => `${k}=${cell(x)}`).join('; ')
  return String(v)
}

function useExec() {
  const labCommand = useOS((s) => s.labCommand)
  const labQuery = useOS((s) => s.labQuery)
  return { labCommand, labQuery }
}

function Prompt({ spec, row, onCancel, onSubmit, busy }) {
  const [vals, setVals] = useState(() => Object.fromEntries((spec.fields || []).map((f) => [f.name, typeof f.default === 'function' ? f.default(row) : (f.default ?? '')])))
  return (
    <Dialog title={spec.title} onClose={onCancel} width={spec.width || 440}
      footer={<><button type="button" className="winos-btn primary" disabled={busy} onClick={() => onSubmit(vals)} data-testid="mmc-prompt-ok">OK</button>
        <button type="button" className="winos-btn" onClick={onCancel}>Cancel</button></>}>
      {spec.text && <div style={{ fontSize: 12, color: '#444', marginBottom: 10 }}>{spec.text}</div>}
      <div className="winos-grid2">
        {(spec.fields || []).map((f) => (
          <label key={f.name} style={{ display: 'contents' }}>
            <span style={{ color: '#666', fontSize: 12 }}>{f.label}:</span>
            {f.options ? (
              <select className="winos-input" value={vals[f.name]} onChange={(e) => setVals({ ...vals, [f.name]: e.target.value })} aria-label={f.label}>
                {(typeof f.options === 'function' ? f.options(row) : f.options).map((o) => (
                  <option key={typeof o === 'object' ? o.value : o} value={typeof o === 'object' ? o.value : o}>{typeof o === 'object' ? o.label : o}</option>
                ))}
              </select>
            ) : (
              <input className="winos-input" type={f.type || 'text'} value={vals[f.name]} aria-label={f.label}
                onChange={(e) => setVals({ ...vals, [f.name]: e.target.value })} />
            )}
          </label>
        ))}
      </div>
    </Dialog>
  )
}

function Tree({ nodes, selected, onSelect, depth = 0, loaded, onLoadChildren }) {
  const [open, setOpen] = useState({})
  return (
    <>
      {nodes.map((n) => {
        const kids = n.children || loaded[n.id]
        const expandable = !!(n.children || n.childrenQuery)
        const isOpen = open[n.id] ?? depth === 0
        const toggle = () => { setOpen({ ...open, [n.id]: !isOpen }); if (n.childrenQuery && !loaded[n.id]) onLoadChildren(n) }
        return (
          <div key={n.id}>
            <div className={`winos-tree-row ${selected === n.id ? 'sel' : ''}`} style={{ paddingLeft: 8 + depth * 14 }}
              {...treeRow(() => { onSelect(n); if (n.childrenQuery && !loaded[n.id]) onLoadChildren(n) }, { expanded: expandable ? !!isOpen : undefined, onToggle: toggle })}>
              {expandable
                ? <ChevronRight size={13} style={{ transform: isOpen ? 'rotate(90deg)' : 'none' }}
                  {...mouseOnly((e) => { e.stopPropagation(); toggle() })} />
                : <span style={{ width: 13, display: 'inline-block' }} />}
              <span>{n.label}</span>
            </div>
            {expandable && isOpen && kids && (
              <Tree nodes={kids} selected={selected} onSelect={onSelect} depth={depth + 1} loaded={loaded} onLoadChildren={onLoadChildren} />
            )}
          </div>
        )
      })}
    </>
  )
}

export default function MMC({ title, nodes, initial, notice, status }) {
  const { labCommand, labQuery } = useExec()
  const graded = useOS((s) => s.graded)
  const [nodeId, setNodeId] = useState(initial || nodes[0].id)
  const [loaded, setLoaded] = useState({})
  const [rows, setRows] = useState([])
  const [detail, setDetail] = useState(null)
  const [sel, setSel] = useState(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')
  const [result, setResult] = useState(null)
  const [lastCmd, setLastCmd] = useState('')
  const [prompt, setPrompt] = useState(null)
  const [busy, setBusy] = useState(false)
  const seq = useRef(0)

  const flat = useMemo(() => {
    const out = {}
    const walk = (list) => list.forEach((n) => { out[n.id] = n; if (n.children) walk(n.children); if (loaded[n.id]) walk(loaded[n.id]) })
    walk(nodes)
    return out
  }, [nodes, loaded])
  const node = flat[nodeId] || nodes[0]
  const view = node.view

  const refresh = useCallback(async () => {
    if (!view || !labQuery) { setRows([]); return }
    const my = ++seq.current
    setLoading(true)
    const cmd = typeof view.query === 'function' ? view.query(node) : view.query
    const res = await labQuery(cmd)
    if (my !== seq.current) return
    setLoading(false)
    if (!res || res.ok === false) { setErr(res?.stderr || res?.error || 'The query failed.'); setRows([]); return }
    setErr('')
    let objs = (res.objects || []).map((o) => (typeof o === 'string' ? { Value: o } : o)).filter((o) => o && typeof o === 'object')
    if (view.transform) objs = view.transform(objs)
    if (view.filter) objs = objs.filter(view.filter)
    setRows(objs)
    setSel((cur) => (cur != null && objs[cur] ? cur : null))
  }, [view, labQuery, node])

  useEffect(() => { setSel(null); setDetail(null); refresh() }, [nodeId]) // eslint-disable-line react-hooks/exhaustive-deps

  const row = sel != null ? rows[sel] : null

  useEffect(() => {
    let live = true
    if (!row || !view?.detail || !labQuery) { setDetail(null); return () => {} }
    labQuery(view.detail(row)).then((res) => { if (live) setDetail(res?.ok === false ? { error: res.stderr } : (res?.objects || [])) })
    return () => { live = false }
  }, [row, view, labQuery])

  const loadChildren = useCallback(async (n) => {
    if (!labQuery) return
    const res = await labQuery(n.childrenQuery.command)
    const kids = (res?.objects || []).map((o) => n.childrenQuery.child(o, n))
    setLoaded((l) => ({ ...l, [n.id]: kids }))
  }, [labQuery])

  useEffect(() => {
    nodes.forEach((n) => { if (n.childrenQuery && n.preload) loadChildren(n) })
  }, [nodes, loadChildren])

  const exec = useCallback(async (cmd) => {
    if (!labCommand) return null
    setBusy(true)
    setLastCmd(cmd)
    try {
      const res = await labCommand(cmd, 'ps')
      setResult(res?.ok === false || res?.stderr ? { ok: false, text: res?.stderr || res?.error || 'The command failed.' } : { ok: true, text: String(res?.stdout || '').trim() || 'The command completed successfully.' })
      await refresh()
      return res
    } finally { setBusy(false) }
  }, [labCommand, refresh])

  const runAction = (a) => {
    if (a.prompt) { setPrompt({ spec: typeof a.prompt === 'function' ? a.prompt(row) : a.prompt, a }); return }
    if (a.confirm && !window.confirm(typeof a.confirm === 'function' ? a.confirm(row) : a.confirm)) return
    exec(a.run(row))
  }
  const actions = (view?.actions || []).filter((a) => (a.needsRow === false || row) && (!a.when || a.when(row)))
  const cols = view?.columns || (rows[0] ? Object.keys(rows[0]).filter((k) => !k.startsWith('_')).slice(0, 7).map((k) => ({ key: k, label: k })) : [])

  if (!graded) return <div className="winos-app" style={{ padding: 16 }}>{notice || 'This console is available in graded labs.'}</div>

  return (
    <div className="winos-app" data-testid={`mmc-${title.replace(/\W+/g, '-').toLowerCase()}`}>
      <div className="winos-toolbar">
        <strong style={{ fontSize: 13 }}>{title}</strong>
        <span style={{ flex: 1 }} />
        <button type="button" className="winos-btn" onClick={refresh} disabled={loading} title="Refresh"><RefreshCw size={13} /> Refresh</button>
      </div>
      <div className="winos-split">
        <div className="winos-tree" style={{ width: 210 }}>
          <Tree nodes={nodes} selected={nodeId} loaded={loaded} onSelect={(n) => setNodeId(n.id)} onLoadChildren={loadChildren} />
        </div>
        <div className="winos-main" style={{ display: 'flex', flexDirection: 'column' }}>
          {node.intro && <div style={{ padding: '8px 12px', fontSize: 12, color: '#555', borderBottom: '1px solid #eee' }}>{node.intro}</div>}
          {err && <div role="alert" style={{ padding: '8px 12px', background: '#fde7e9', color: '#c42b1c', fontSize: 12, whiteSpace: 'pre-wrap' }}>{err}</div>}
          <div style={{ flex: 1, minHeight: 80, overflow: 'auto' }}>
            {view ? (
              <table className="winos-table">
                <thead><tr>{cols.map((c) => <th key={c.key} style={c.w ? { width: c.w } : undefined}>{c.label}</th>)}</tr></thead>
                <tbody>
                  {rows.map((r, i) => (
                    <tr key={i} className={sel === i ? 'sel' : ''} {...pressable(() => setSel(i), { onDoubleClick: () => { const a = (view.actions || []).find((x) => x.primary); if (a) { setSel(i); setTimeout(() => runAction(a), 0) } }, role: null })}>
                      {cols.map((c) => <td key={c.key}>{c.render ? c.render(r) : cell(r[c.key])}</td>)}
                    </tr>
                  ))}
                  {!rows.length && !loading && <tr><td colSpan={Math.max(1, cols.length)} style={{ color: '#888', padding: 14 }}>{view.empty || 'There are no items to show in this view.'}</td></tr>}
                  {loading && <tr><td colSpan={Math.max(1, cols.length)} style={{ color: '#888', padding: 14 }}>Loading…</td></tr>}
                </tbody>
              </table>
            ) : <div style={{ padding: 16, fontSize: 12.5, color: '#555' }}>{node.body}</div>}
          </div>
          {row && view?.detail && (
            <div style={{ flex: 'none', maxHeight: 150, overflow: 'auto', borderTop: '1px solid #ddd', background: '#fbfbfb', padding: '6px 12px', fontSize: 12 }} data-testid="mmc-detail">
              {detail?.error ? <span style={{ color: '#c42b1c' }}>{detail.error}</span> : (detail || []).map((d, i) => (
                <div key={i} style={{ marginBottom: 4 }}>{Object.entries(d).filter(([k]) => !k.startsWith('_')).map(([k, v]) => <span key={k} style={{ marginRight: 14 }}><b>{k}:</b> {cell(v)}</span>)}</div>
              ))}
            </div>
          )}
        </div>
        <div style={{ width: 190, flex: 'none', borderLeft: '1px solid #e2e2e2', background: '#fafafa', overflow: 'auto', fontSize: 12.5 }} data-testid="mmc-actions">
          <div style={{ padding: '6px 10px', fontWeight: 600, background: '#eef3f9', borderBottom: '1px solid #dde' }}>Actions</div>
          {actions.length === 0 && <div style={{ padding: 10, color: '#888' }}>{view ? 'Select an item.' : 'No actions.'}</div>}
          {actions.map((a) => (
            <button key={a.label} type="button" className="winos-btn" disabled={busy}
              style={{ display: 'block', width: 'calc(100% - 12px)', margin: '4px 6px', textAlign: 'left', color: a.danger ? '#c42b1c' : undefined }}
              onClick={() => runAction(a)}>{a.label}</button>
          ))}
        </div>
      </div>
      <div className="winos-status" style={{ height: 'auto', minHeight: 24, flexDirection: 'column', alignItems: 'stretch', gap: 2, padding: '3px 10px' }}>
        {result && <div role="status" data-testid="mmc-result" style={{ color: result.ok ? '#107c10' : '#c42b1c', whiteSpace: 'pre-wrap', fontSize: '0.75rem' }}>{result.text}</div>}
        <div style={{ display: 'flex', gap: 10, justifyContent: 'space-between' }}>
          <span>{status ? status(rows) : `${rows.length} item(s)`}</span>
          {lastCmd && <span title="The PowerShell command this console ran on the server" style={{ fontFamily: 'Consolas, monospace', fontSize: '0.75rem', color: '#334', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '65%' }}><TermIcon size={11} style={{ verticalAlign: -1 }} /> {lastCmd}</span>}
        </div>
      </div>
      {prompt && (
        <Prompt spec={prompt.spec} row={row} busy={busy} onCancel={() => setPrompt(null)}
          onSubmit={async (vals) => { const cmd = prompt.a.build ? prompt.a.build(vals, row) : prompt.a.run(row, vals); setPrompt(null); await exec(cmd) }} />
      )}
    </div>
  )
}
