import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { RefreshCw, Save, Play, RotateCcw, Terminal, Info, FileText } from 'lucide-react'
import toast from 'react-hot-toast'
import { cfgLabApi } from '../../api/cfglab'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { LabChromeControls } from '../lab/LabChromeBar'

/**
 * Shared console for the configuration-driven labs (OpenTelemetry Collector, service mesh): file editor with save/apply,
 * a command terminal, read-only viewers computed by the backend model (never editable) and the per-task checklist.
 * Every state change goes through `edit_file`, `apply_file`, `reset_file` or `run_command`: there is no one-click fix.
 */
const THEMES = {
  otel: { accent: '#4f46e5', border: '#c7d2fe', ink: '#1e1b4b', title: 'OpenTelemetry console', applyLabel: 'Apply (kubectl apply -f)', primary: 'bg-indigo-600 border-indigo-600' },
  mesh: { accent: '#0f766e', border: '#99f6e4', ink: '#042f2e', title: 'Service mesh console', applyLabel: 'Apply', primary: 'bg-teal-700 border-teal-700' },
}

const TABS = {
  otel: [['terminal', 'Terminal'], ['traces', 'Traces (Tempo)'], ['metrics', 'Metrics (Prometheus)'], ['logs', 'Logs (Loki)'], ['collector', 'Collector'], ['sdk', 'Services (SDK)']],
  mesh: [['terminal', 'Terminal'], ['traffic', 'Send request'], ['graph', 'Service graph'], ['objects', 'Mesh objects'], ['pods', 'Pods & namespaces'], ['analysis', 'Analysis']],
}

function Table({ head, rows, testId, empty = 'Nothing yet.' }) {
  if (!rows.length) return <div className="text-sm text-slate-500 p-3" data-testid={testId}>{empty}</div>
  return (
    <div className="overflow-auto" data-testid={testId}>
      <table className="w-full text-[12px] font-mono">
        <thead><tr>{head.map((h) => <th key={h} className="text-left px-2 py-1 border-b border-slate-200 text-slate-500 font-semibold whitespace-nowrap">{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="odd:bg-slate-50">{r.map((c, j) => <td key={j} className={`px-2 py-1 align-top ${typeof c === 'number' ? 'whitespace-nowrap' : 'whitespace-pre-wrap break-words'}`}>{c}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Badge({ children, tone = 'slate' }) {
  const t = { green: 'bg-emerald-100 text-emerald-800', red: 'bg-red-100 text-red-800', amber: 'bg-amber-100 text-amber-800', slate: 'bg-slate-100 text-slate-700' }[tone]
  return <span className={`inline-block rounded px-1.5 py-0.5 text-[11px] font-semibold ${t}`}>{children}</span>
}

/** The Prometheus "expression browser": a PromQL box (instant queries) over the series the Collector's prometheus exporter exposes. */
function PromExpressionBrowser({ onQuery }) {
  const [expr, setExpr] = useState('')
  const [out, setOut] = useState(null)
  const run = async (e) => {
    e?.preventDefault()
    if (!expr.trim()) return
    setOut(await onQuery(expr.trim()))
  }
  const rows = out?.promql?.result
  return (
    <div className="p-2 border-b bg-slate-50" data-testid="cfg-promql">
      <form onSubmit={run} className="flex gap-2">
        <input data-testid="cfg-promql-input" aria-label="PromQL expression" spellCheck={false} autoComplete="off" value={expr} onChange={(e) => setExpr(e.target.value)}
          placeholder="Expression, e.g. sum by (job) (app_orders_placed_total)" className="flex-1 font-mono text-[12px] border rounded px-2 py-1 bg-white text-slate-900" />
        <button type="submit" data-testid="cfg-promql-run" className="px-3 py-1 rounded border text-sm bg-white">Execute</button>
      </form>
      {out && out.ok === false && <div className="mt-1 text-[12px] text-red-700 font-mono" data-testid="cfg-promql-error">{out.error || out.message}</div>}
      {Array.isArray(rows) && (
        <div className="mt-1 overflow-auto max-h-40 font-mono text-[11px]" data-testid="cfg-promql-result">
          {rows.length === 0 ? <div className="text-slate-500">Empty query result</div> : rows.map((r, i) => (
            <div key={i} className="flex gap-3 border-b border-slate-100 py-0.5"><span className="flex-1 break-all">{Object.entries(r.metric || {}).map(([k, v]) => `${k}="${v}"`).join(', ') || '{}'}</span><span className="font-semibold">{r.value?.[1]}</span></div>
          ))}
        </div>
      )}
      {out?.promql && !Array.isArray(rows) && <div className="mt-1 font-mono text-[11px]" data-testid="cfg-promql-result">{JSON.stringify(out.promql.result)}</div>}
    </div>
  )
}

const SPAN_COLORS = ['#4f46e5', '#0891b2', '#7c3aed', '#059669', '#d97706', '#be185d', '#475569']

/** Order spans depth-first from the roots (spans whose parent is not part of the trace are roots) and compute indentation. */
function layoutSpans(detail) {
  const ids = new Set(detail.map((s) => s.id))
  const kids = {}
  detail.forEach((s) => { const k = ids.has(s.parent) ? s.parent : '__root'; (kids[k] = kids[k] || []).push(s) })
  const out = []
  const walk = (k, depth) => (kids[k] || []).sort((a, b) => a.offset_ms - b.offset_ms).forEach((s) => { out.push({ ...s, depth }); walk(s.id, depth + 1) })
  walk('__root', 0)
  return out
}

/** A Jaeger-style trace view: one row per span with a timeline bar, errors in red, attributes of the selected span below. */
function TraceWaterfall({ row }) {
  const [sel, setSel] = useState('')
  const spans = useMemo(() => layoutSpans(row.detail || []), [row])
  const services = useMemo(() => [...new Set(spans.map((s) => s.service))], [spans])
  const total = Math.max(row.duration_ms || 1, 1)
  const cur = spans.find((s) => s.id === sel)
  return (
    <div className="border rounded bg-white" data-testid="cfg-waterfall">
      <div className="px-3 py-2 border-b text-[12px] flex flex-wrap gap-x-4 gap-y-1">
        <strong>Trace {row.trace_id}</strong>
        <span>{row.spans} span(s)</span><span>{row.services.length} service(s)</span><span>{row.duration_ms} ms</span>
        {row.roots > 1 && <span className="text-red-700 font-semibold">{row.roots} root spans: the context was not propagated</span>}
        <span className="ml-auto flex gap-2">{services.map((s, i) => <span key={s} className="inline-flex items-center gap-1"><i className="inline-block w-2.5 h-2.5 rounded-sm" style={{ background: SPAN_COLORS[i % SPAN_COLORS.length] }} />{s}</span>)}</span>
      </div>
      <div className="overflow-auto max-h-64" role="tree" aria-label="spans">
        {spans.map((s) => (
          <button key={s.id} type="button" role="treeitem" aria-selected={sel === s.id} onClick={() => setSel(s.id)} data-testid="cfg-span-row"
            className={`w-full grid grid-cols-[minmax(220px,38%)_1fr] items-center text-left text-[11px] font-mono border-b border-slate-100 hover:bg-slate-50 ${sel === s.id ? 'bg-indigo-50' : ''}`}>
            <span className="px-2 py-1 truncate" style={{ paddingLeft: 8 + s.depth * 14 }} title={`${s.service}: ${s.name}`}>
              <span className="font-semibold">{s.service}</span> <span className="text-slate-600">{s.name}</span>
            </span>
            <span className="relative h-5 mr-2">
              <span className="absolute top-1 h-3 rounded-sm" title={`${s.duration_ms} ms`}
                style={{ left: `${(s.offset_ms / total) * 100}%`, width: `${Math.max((s.duration_ms / total) * 100, 0.8)}%`, background: s.status === 'error' ? '#dc2626' : SPAN_COLORS[services.indexOf(s.service) % SPAN_COLORS.length] }} />
              {(s.offset_ms + s.duration_ms) / total < 0.8
                ? <span className="absolute top-0.5 text-[10px] text-slate-500" style={{ left: `${(s.offset_ms / total) * 100 + (s.duration_ms / total) * 100 + 0.8}%` }}>{s.duration_ms} ms</span>
                : <span className="absolute top-0.5 text-[10px] text-white font-semibold" style={{ left: `${(s.offset_ms / total) * 100 + 0.8}%` }}>{s.duration_ms} ms</span>}
            </span>
          </button>
        ))}
      </div>
      {cur && (
        <div className="p-2 text-[11px] font-mono bg-slate-50" data-testid="cfg-span-detail">
          <div className="font-semibold mb-1">{cur.service}: {cur.name} ({cur.kind}, {cur.status}{cur.message ? ` - ${cur.message}` : ''})</div>
          <div className="grid grid-cols-2 gap-3">
            <div><div className="text-slate-500">Span attributes</div>{Object.entries(cur.attrs).length ? Object.entries(cur.attrs).map(([k, v]) => <div key={k}>{k} = {v}</div>) : <div className="text-slate-400">none</div>}</div>
            <div><div className="text-slate-500">Resource</div>{Object.entries(cur.resource).map(([k, v]) => <div key={k}>{k} = {v}</div>)}</div>
          </div>
        </div>
      )}
    </div>
  )
}

function OtelViews({ tab, views, onQuery }) {
  const [openTrace, setOpenTrace] = useState('')
  const [svcFilter, setSvcFilter] = useState('')
  const [errOnly, setErrOnly] = useState(false)
  const [logText, setLogText] = useState('')
  const [logSev, setLogSev] = useState('')
  if (tab === 'traces') {
    const t = views.traces
    return (
      <div>
        <div className="text-[11px] text-slate-500 px-2 pt-2 flex flex-wrap items-center gap-3">
          <span>{t.total} trace(s) stored; spans stored: {views.summary.spans_stored}; requests sent by the shop: {views.summary.requests_sent}</span>
          <label className="inline-flex items-center gap-1">Service
            <select data-testid="cfg-trace-service" className="border rounded px-1 py-0.5 bg-white text-slate-900" value={svcFilter} onChange={(e) => setSvcFilter(e.target.value)}>
              <option value="">all</option>{[...new Set(t.rows.flatMap((r) => r.services))].sort().map((s) => <option key={s} value={s}>{s}</option>)}
            </select></label>
          <label className="inline-flex items-center gap-1"><input type="checkbox" data-testid="cfg-trace-errors" checked={errOnly} onChange={(e) => setErrOnly(e.target.checked)} /> errors only</label>
        </div>
        {openTrace && t.rows.find((r) => r.trace_id === openTrace) && <div className="p-2"><TraceWaterfall row={t.rows.find((r) => r.trace_id === openTrace)} /></div>}
        <Table testId="cfg-view-traces" head={['trace (click to open)', 'root', 'spans', 'services', 'roots', 'ms', 'status']}
          rows={t.rows.filter((r) => (!svcFilter || r.services.includes(svcFilter)) && (!errOnly || r.status === 'error')).map((r) => [
            <button key={r.trace_id} type="button" data-testid="cfg-trace-open" className={`underline text-indigo-700 ${openTrace === r.trace_id ? 'font-bold' : ''}`} onClick={() => setOpenTrace(openTrace === r.trace_id ? '' : r.trace_id)}>{r.trace_id}</button>,
            r.root, r.spans, r.services.join(', '), r.roots, r.duration_ms, r.status])} empty="No trace reached Tempo." />
      </div>
    )
  }
  if (tab === 'metrics') {
    const m = views.metrics
    return (
      <div>
        <PromExpressionBrowser onQuery={onQuery} />
        <div className="text-[11px] text-slate-500 px-2 pt-2">{m.total} series stored</div>
        <Table testId="cfg-view-metrics" head={['metric', 'service', 'labels', 'temporality', 'value']}
          rows={m.rows.map((r) => [r.name, r.service, Object.entries(r.labels).map(([k, v]) => `${k}=${v}`).join(' '), r.temporality, r.value ?? `count=${r.count} sum=${r.sum}`])} empty="No metric reached Prometheus." />
      </div>
    )
  }
  if (tab === 'logs') {
    const l = views.logs
    return (
      <div>
        <div className="text-[11px] text-slate-500 px-2 pt-2 flex flex-wrap items-center gap-3">
          <span>{l.total} log record(s) stored (first {l.rows.length} shown)</span>
          <input data-testid="cfg-log-text" aria-label="Filter log lines" placeholder='line contains ...' className="border rounded px-1 py-0.5 bg-white text-slate-900 text-[11px]" value={logText} onChange={(e) => setLogText(e.target.value)} />
          <select data-testid="cfg-log-severity" aria-label="Severity" className="border rounded px-1 py-0.5 bg-white text-slate-900" value={logSev} onChange={(e) => setLogSev(e.target.value)}>
            <option value="">any severity</option><option>INFO</option><option>ERROR</option></select>
        </div>
        <Table testId="cfg-view-logs" head={['ms', 'service', 'sev', 'body', 'trace']}
          rows={l.rows.filter((r) => (!logSev || r.severity === logSev) && (!logText || r.body.includes(logText))).map((r) => [r.time_ms, r.service, r.severity, r.body, r.trace_id || '-'])} empty="No log record reached Loki." />
      </div>
    )
  }
  if (tab === 'collector') {
    const c = views.collector
    const tone = c.status === 'running' ? 'green' : 'red'
    return (
      <div className="p-3 text-sm space-y-2" data-testid="cfg-view-collector">
        <div>Collector pod: <Badge tone={tone}>{c.status}</Badge> {c.detail && <span className="text-slate-600 text-[12px]">{c.detail}</span>}</div>
        {c.oom && <div className="text-red-700 text-[12px]">The container was OOMKilled during the burst.</div>}
        <div className="text-[11px] text-slate-500">debug exporter lines written: {c.debug_lines}</div>
        {(c.pipelines || []).length > 0 && (
          <div data-testid="cfg-pipelines" className="space-y-1">
            <div className="text-[11px] font-semibold text-slate-600">Pipelines (as parsed from collector.yaml{c.extensions?.length ? `; extensions: ${c.extensions.join(', ')}` : ''})</div>
            {c.pipelines.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center gap-1 text-[11px] font-mono border rounded px-2 py-1 bg-slate-50">
                <span className="font-semibold w-24">{p.id}</span>
                {[['receivers', p.receivers, 'bg-sky-100 text-sky-900'], ['processors', p.processors, 'bg-amber-100 text-amber-900'], ['exporters', p.exporters, 'bg-emerald-100 text-emerald-900']].map(([k, items, cls], gi) => (
                  <span key={k} className="inline-flex items-center gap-1">{gi > 0 && <span aria-hidden="true">&rarr;</span>}
                    {items.length ? items.map((i) => <span key={i} className={`px-1.5 py-0.5 rounded ${cls}`} title={k}>{i}</span>) : <span className="text-slate-400">(no {k})</span>}</span>
                ))}
              </div>
            ))}
          </div>
        )}
        <pre className="bg-slate-900 text-slate-100 text-[11px] p-2 rounded overflow-auto max-h-72 whitespace-pre-wrap">{(c.log || []).join('\n') || '(no warnings or errors)'}</pre>
      </div>
    )
  }
  return (
    <Table testId="cfg-view-sdk" head={['service', 'resource service.name', 'protocol', 'endpoint', 'propagators', 'sampler', 'exports', 'messages']}
      rows={views.sdk.map((s) => [s.service, s.resource_service_name, s.protocol, s.endpoint, s.propagators.join(','), s.sampler,
        s.exports_ok ? 'ok' : 'FAILING', (s.messages || []).join('\n')])} />
  )
}

/** Kiali-style service graph: workloads in columns by call depth, dashed edges are application dependencies, solid edges carry the observed traffic. */
function MeshGraph({ graph }) {
  const { nodes, edges } = graph
  const layout = useMemo(() => {
    const level = {}
    nodes.forEach((n) => { level[n.id] = 0 })
    for (let pass = 0; pass < nodes.length; pass += 1) {
      edges.forEach((e) => { if (level[e.src] + 1 > level[e.dst]) level[e.dst] = Math.min(level[e.src] + 1, nodes.length) })
    }
    const cols = {}
    nodes.forEach((n) => { (cols[level[n.id]] = cols[level[n.id]] || []).push(n) })
    const pos = {}
    Object.entries(cols).forEach(([lv, list]) => list.forEach((n, i) => { pos[n.id] = { x: 20 + Number(lv) * 230, y: 20 + i * 92 } }))
    const w = 20 + (Math.max(0, ...Object.keys(cols).map(Number)) + 1) * 230
    const h = 40 + Math.max(1, ...Object.values(cols).map((c) => c.length)) * 92
    return { pos, w, h }
  }, [nodes, edges])
  if (!nodes.length) return <div className="p-3 text-sm text-slate-500" data-testid="cfg-graph">No workloads.</div>
  const tone = (e) => (e.dependency ? '#94a3b8' : e.fail === 0 ? '#059669' : e.ok === 0 ? '#dc2626' : '#d97706')
  return (
    <div className="p-2" data-testid="cfg-graph">
      <div className="text-[11px] text-slate-500 mb-1">Workloads grouped by app with their versions. Solid edges are traffic you sent from the Send request tab or the terminal (green: all OK, amber: some errors, red: all failed); dashed edges are application dependencies (who calls whom). A red border means a pod without a sidecar.</div>
      <svg role="img" aria-label="Service graph" width={layout.w} height={layout.h} className="bg-slate-50 border rounded">
        <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#64748b" /></marker></defs>
        {edges.map((e, i) => {
          const a = layout.pos[e.src]
          const b = layout.pos[e.dst]
          if (!a || !b) return null
          const x1 = a.x + 170; const y1 = a.y + 28; const x2 = b.x; const y2 = b.y + 28
          const label = e.dependency ? 'calls' : `${e.n} req: ${e.ok} ok${e.fail ? `, ${e.fail} failed (${e.flags.join(' ')})` : ''}${Object.keys(e.versions).length ? ` | ${Object.entries(e.versions).map(([v, c]) => `${v} ${Math.round((100 * c) / Math.max(e.ok, 1))}%`).join(' ')}` : ''}`
          return (
            <g key={`${e.src}-${e.dst}-${i}`} data-testid="cfg-graph-edge">
              <path d={`M${x1} ${y1} C ${x1 + 40} ${y1}, ${x2 - 40} ${y2}, ${x2} ${y2}`} fill="none" stroke={tone(e)} strokeWidth={e.dependency ? 1.5 : 2.5} strokeDasharray={e.dependency ? '5 4' : undefined} markerEnd="url(#arrow)" />
              <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 - 6} textAnchor="middle" fontSize="10" fill="#334155" style={{ paintOrder: 'stroke', stroke: '#f8fafc', strokeWidth: 3 }}>{label}</text>
            </g>
          )
        })}
        {nodes.map((n) => {
          const p = layout.pos[n.id]
          return (
            <g key={n.id} data-testid="cfg-graph-node" transform={`translate(${p.x},${p.y})`}>
              <rect width="170" height="56" rx="8" fill="#ffffff" stroke={n.sidecar ? '#0f766e' : '#dc2626'} strokeWidth="2" />
              <text x="10" y="20" fontSize="12" fontWeight="700" fill="#0f172a">{n.app}</text>
              <text x="10" y="35" fontSize="10" fill="#475569">{n.ns}{n.service ? '' : ' (client)'}</text>
              <text x="10" y="49" fontSize="10" fill="#0f766e">{Object.entries(n.versions).map(([v, c]) => `${v} x${c}`).join('  ')}</text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}

function MeshViews({ tab, views, onSend }) {
  const sources = useMemo(() => {
    const seen = []
    views.pods.forEach((p) => { const k = `${p.ns}/${p.deploy}`; if (!seen.includes(k)) seen.push(k) })
    return seen
  }, [views.pods])
  const [from, setFrom] = useState('')
  const [url, setUrl] = useState('http://reviews.shop:9080/reviews/1')
  const [headers, setHeaders] = useState('')
  const [method, setMethod] = useState('GET')
  const [count, setCount] = useState(1)
  const [conc, setConc] = useState(1)
  const src = from || (sources.includes('shop/sleep') ? 'shop/sleep' : sources[0]) || ''
  if (tab === 'traffic') {
    const send = () => {
      const [ns, dep] = src.split('/')
      const hs = headers.split(';').map((h) => h.trim()).filter(Boolean).map((h) => `-H '${h}'`).join(' ')
      const flags = `-s -i -X ${method} ${hs} ${count > 1 ? `--count ${count}` : ''} ${conc > 1 ? `--concurrent ${conc}` : ''}`.replace(/\s+/g, ' ')
      onSend(src === 'shop/sleep' ? `curl ${flags} ${url}` : `kubectl exec ${dep} -n ${ns} -- curl ${flags} ${url}`)
    }
    return (
      <div className="p-3 text-sm space-y-3">
        <div className="grid grid-cols-6 gap-2 items-end">
          <label className="col-span-2 text-[11px] text-slate-600">From pod (deployment)
            <select data-testid="cfg-traffic-from" className="block w-full border rounded px-2 py-1 text-sm bg-white text-slate-900" value={src} onChange={(e) => setFrom(e.target.value)}>
              {sources.map((s) => <option key={s} value={s}>{s}</option>)}
            </select></label>
          <label className="col-span-4 text-[11px] text-slate-600">URL
            <input data-testid="cfg-traffic-url" className="block w-full border rounded px-2 py-1 text-sm font-mono bg-white text-slate-900" value={url} onChange={(e) => setUrl(e.target.value)} /></label>
          <label className="col-span-3 text-[11px] text-slate-600">Headers (name: value; name: value)
            <input data-testid="cfg-traffic-headers" className="block w-full border rounded px-2 py-1 text-sm font-mono bg-white text-slate-900" value={headers} onChange={(e) => setHeaders(e.target.value)} /></label>
          <label className="text-[11px] text-slate-600">Method
            <select className="block w-full border rounded px-2 py-1 text-sm bg-white text-slate-900" value={method} onChange={(e) => setMethod(e.target.value)}>
              {['GET', 'POST', 'PUT', 'DELETE'].map((m) => <option key={m}>{m}</option>)}</select></label>
          <label className="text-[11px] text-slate-600">Requests
            <input type="number" min="1" max="500" className="block w-full border rounded px-2 py-1 text-sm bg-white text-slate-900" value={count} onChange={(e) => setCount(Number(e.target.value) || 1)} /></label>
          <label className="text-[11px] text-slate-600">Concurrent
            <input type="number" min="1" max="500" className="block w-full border rounded px-2 py-1 text-sm bg-white text-slate-900" value={conc} onChange={(e) => setConc(Number(e.target.value) || 1)} /></label>
        </div>
        <button type="button" data-testid="cfg-traffic-send" onClick={send} className="inline-flex items-center gap-1 px-3 py-1.5 rounded text-white text-sm" style={{ background: '#0f766e' }}><Play size={13} /> Send</button>
        <Table testId="cfg-view-traffic" head={['from', 'request', 'n', 'HTTP', 'flags', 'version', 'ms', 'note']}
          rows={[...views.traffic].reverse().flatMap((t) => t.results.map((r, i) => [i === 0 ? t.from : '', i === 0 ? `${t.method} ${t.url}` : '', r.n,
            r.code || `curl exit ${r.exit}`, r.flags, r.version, i === 0 && t.latency_ms != null ? t.latency_ms : '', i === 0 ? t.note : '']))} empty="Send a request to see what the mesh does with it." />
      </div>
    )
  }
  if (tab === 'graph') return <MeshGraph graph={views.graph || { nodes: [], edges: [] }} />
  if (tab === 'objects') {
    return (
      <div>
        <div className="text-[11px] text-slate-500 px-2 pt-2">Egress policy: {views.outbound}</div>
        <Table testId="cfg-view-objects" head={['kind', 'namespace', 'name', 'summary']} rows={views.objects.map((o) => [o.kind, o.ns, o.name, o.summary])} empty="No mesh objects applied." />
      </div>
    )
  }
  if (tab === 'pods') {
    return (
      <div className="space-y-3">
        <Table testId="cfg-view-namespaces" head={['namespace', 'labels', 'sidecar injection']}
          rows={views.namespaces.map((n) => [n.name, Object.entries(n.labels).map(([k, v]) => `${k}=${v}`).join(' ') || '-', n.injection ? 'enabled' : 'off'])} />
        <Table testId="cfg-view-pods" head={['namespace', 'pod', 'ready', 'service account', 'labels']}
          rows={views.pods.map((p) => [p.ns, p.name, p.ready, p.serviceAccount, Object.entries(p.labels).map(([k, v]) => `${k}=${v}`).join(' ')])} />
      </div>
    )
  }
  return (
    <div className="p-3" data-testid="cfg-view-analysis">
      <div className="text-[11px] text-slate-500 mb-2">istioctl analyze -A (live)</div>
      <pre className="bg-slate-900 text-slate-100 text-[11px] p-2 rounded overflow-auto max-h-80 whitespace-pre-wrap">{views.analysis.join('\n') || '✔ No validation issues found when analyzing all namespaces.'}</pre>
    </div>
  )
}

export default function ConfigLabConsole({
  kind, sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend, hintsLabel, checkDisabled, extendDisabled, embedded = false,
}) {
  const theme = THEMES[kind]
  const api = useMemo(() => cfgLabApi(kind), [kind])
  const slug = scenario?.slug || ''
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [file, setFile] = useState('')
  const [drafts, setDrafts] = useState({})
  const [tab, setTab] = useState('terminal')
  const [cmd, setCmd] = useState('')
  const [busy, setBusy] = useState(false)
  const [tasksOpen, setTasksOpen] = useState(true)
  const [aboutOpen, setAboutOpen] = useState(false)
  const termRef = useRef(null)

  const adopt = useCallback((data) => {
    setState(data)
    setDrafts((d) => {
      const next = { ...d }
      for (const f of data.files) if (!(f.name in next) || next[f.name] === undefined || !f.editable) next[f.name] = f.content
      return next
    })
    setFile((cur) => cur || data.files[0]?.name || '')
  }, [])

  const load = useCallback(async () => {
    if (!sessionId) { setError('Start the lab to use this console.'); return }
    try {
      adopt(await api.getState(sessionId, slug))
      setError('')
    } catch {
      setError('Could not load the console')
    }
  }, [api, sessionId, slug, adopt])

  useEffect(() => { load() }, [load])
  useEffect(() => { if (termRef.current) termRef.current.scrollTop = termRef.current.scrollHeight }, [state?.commands?.length, tab])

  const act = useCallback(async (action, payload, ok) => {
    setBusy(true)
    try {
      const res = await api.action(sessionId, action, payload)
      if (res?.ok === false) toast.error(res.error || 'Refused')
      else if (ok) toast.success(ok)
      if (res?.state) adopt(res.state)
      else await load()
      return res
    } catch {
      toast.error('Action failed')
      return null
    } finally {
      setBusy(false)
    }
  }, [api, sessionId, adopt, load])

  const cur = state?.files.find((f) => f.name === file)
  const dirty = !!cur && cur.editable && drafts[file] !== cur.content
  const save = () => act('edit_file', { file, content: drafts[file] }, `Saved ${file}`)
  const apply = async () => {
    if (dirty) {
      const r = await act('edit_file', { file, content: drafts[file] })
      if (r?.ok === false) return
    }
    await act('apply_file', { file }, `Applied ${file}`)
    setTab('terminal')
  }
  const runCmd = async (line) => {
    if (!line.trim()) return
    await act('run_command', { command: line })
    setCmd('')
    setTab('terminal')
  }

  if (error && !state) return <div className="p-6 text-sm text-slate-600" data-testid="cfg-error">{error}</div>
  if (!state) return <div className="p-6 text-sm text-slate-500">Loading…</div>
  const graded = state.graded
  const goal = state.goal || {}

  return (
    <div className={`flex flex-col ${embedded ? '' : 'h-full'} min-h-0 bg-slate-50 text-slate-900`} data-testid={`${kind}-console`}
      style={embedded ? { height: 'calc(100vh - 190px)', minHeight: 560 } : undefined}>
      <div className="flex items-center justify-between gap-3 px-4 py-2 border-b bg-white" style={{ borderColor: theme.border }}>
        <div className="flex items-center gap-2 min-w-0">
          <Terminal size={18} style={{ color: theme.accent }} />
          <span className="font-semibold">{theme.title}</span>
          <span className="text-xs text-slate-500 truncate hidden sm:inline">{goal.title || scenario?.title || slug}</span>
        </div>
        <div className="flex items-center gap-2 flex-wrap justify-end">
          <button type="button" className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded border text-xs" onClick={() => setAboutOpen((v) => !v)} data-testid="cfg-about"><Info size={13} /> About this model</button>
          <button type="button" className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded border text-xs" onClick={load}><RefreshCw size={13} /> Refresh</button>
          <LabChromeControls buttonClass="px-2.5 py-1.5 rounded border text-xs" primaryClass={`px-2.5 py-1.5 rounded border text-xs font-semibold text-white ${theme.primary}`}
            onHints={onHints} onCheck={onCheck} onExtend={onExtend} onStop={onStop} onBackToTerminal={onExit} hintsLabel={hintsLabel || 'Hints'}
            checkDisabled={checkDisabled} extendDisabled={extendDisabled} />
        </div>
      </div>
      {goal.objective && <div className="px-4 py-2 text-[13px] bg-white border-b" style={{ borderColor: theme.border }} data-testid="cfg-ticket"><strong>Ticket:</strong> {goal.objective}</div>}
      {aboutOpen && (
        <div className="px-4 py-2 text-[12px] bg-amber-50 border-b border-amber-200" data-testid="cfg-limitations">
          <strong>This is a model, not the real product.</strong>
          <ul className="list-disc ml-5 mt-1">{(state.limitations || []).map((l, i) => <li key={i}>{l}</li>)}</ul>
        </div>
      )}
      <div className="flex flex-1 min-h-0">
        <div className="flex-1 min-w-0 min-h-0 grid grid-cols-1 lg:grid-cols-2 gap-0 overflow-hidden">
          <section className="flex flex-col min-h-0 overflow-hidden border-r" style={{ borderColor: theme.border }} aria-label="Files">
            <div className="flex items-center gap-1 px-2 pt-2 flex-wrap">
              {state.files.map((f) => (
                <button key={f.name} type="button" data-testid={`cfg-file-${f.name}`} onClick={() => setFile(f.name)}
                  className={`inline-flex items-center gap-1 px-2 py-1 rounded-t text-xs border ${file === f.name ? 'bg-white font-semibold' : 'bg-slate-100'}`}>
                  <FileText size={11} />{f.name}{f.editable && drafts[f.name] !== f.content ? ' •' : ''}{f.editable && f.dirty ? ' (saved, not applied)' : ''}{!f.editable ? ' (read-only)' : ''}
                </button>
              ))}
            </div>
            <textarea data-testid="cfg-editor" aria-label={`Editor for ${file}`} spellCheck={false} readOnly={!cur?.editable} style={{ fontVariantLigatures: 'none' }}
              className="flex-1 min-h-[200px] w-full font-mono text-[12px] leading-5 p-3 border bg-white resize-none outline-none overflow-auto"
              value={drafts[file] ?? ''} onChange={(e) => setDrafts({ ...drafts, [file]: e.target.value })} />
            {cur?.editable && (
              <div className="flex items-center gap-2 p-2 bg-white border-t">
                <button type="button" data-testid="cfg-save" disabled={busy || !dirty} onClick={save} className="inline-flex items-center gap-1 px-3 py-1.5 rounded border text-sm disabled:opacity-50"><Save size={13} /> Save</button>
                <button type="button" data-testid="cfg-apply" disabled={busy} onClick={apply} className="inline-flex items-center gap-1 px-3 py-1.5 rounded text-white text-sm disabled:opacity-50" style={{ background: theme.accent }}><Play size={13} /> {theme.applyLabel}</button>
                {kind === 'otel' && <button type="button" data-testid="cfg-reset" disabled={busy} onClick={() => act('reset_file', { file }).then(() => setDrafts((d) => ({ ...d, [file]: undefined })))} className="inline-flex items-center gap-1 px-3 py-1.5 rounded border text-sm"><RotateCcw size={13} /> Reset to deployed</button>}
                {dirty && <span className="text-[11px] text-amber-700">unsaved changes</span>}
              </div>
            )}
          </section>
          <section className="flex flex-col min-h-0 overflow-hidden bg-white" aria-label="Viewers">
            <div className="flex gap-1 px-2 pt-2 border-b flex-wrap" role="tablist">
              {TABS[kind].map(([id, label]) => (
                <button key={id} type="button" role="tab" aria-selected={tab === id} data-testid={`cfg-tab-${id}`} onClick={() => setTab(id)}
                  className={`px-2.5 py-1.5 text-xs rounded-t border-b-2 ${tab === id ? 'font-semibold' : 'text-slate-600'}`} style={{ borderColor: tab === id ? theme.accent : 'transparent' }}>{label}</button>
              ))}
            </div>
            <div className="flex-1 min-h-0 overflow-auto">
              {tab === 'terminal' ? (
                <div className="flex flex-col h-full">
                  <div ref={termRef} className="flex-1 overflow-auto bg-slate-900 text-slate-100 p-2 text-[12px] font-mono" data-testid="cfg-terminal">
                    {(state.commands || []).length === 0 && <div className="text-slate-400">Type `help` for the commands of this console.</div>}
                    {(state.commands || []).map((c, i) => (
                      <div key={i} className="mb-2">
                        <div className="text-emerald-300">$ {c.cmd}</div>
                        <pre className={`whitespace-pre-wrap ${c.ok ? '' : 'text-red-300'}`}>{c.out}</pre>
                      </div>
                    ))}
                  </div>
                  <form className="flex gap-2 p-2 border-t bg-slate-100" onSubmit={(e) => { e.preventDefault(); runCmd(cmd) }}>
                    <span className="font-mono text-sm pt-1">$</span>
                    <input data-testid="cfg-terminal-input" aria-label="Command" autoComplete="off" spellCheck={false} className="flex-1 font-mono text-[12px] border rounded px-2 py-1 bg-white text-slate-900"
                      value={cmd} onChange={(e) => setCmd(e.target.value)} placeholder={kind === 'otel' ? 'otelcol validate --config collector.yaml' : 'istioctl analyze -n shop'} />
                    <button type="submit" data-testid="cfg-terminal-run" disabled={busy} className="px-3 py-1 rounded border text-sm">Run</button>
                  </form>
                </div>
              ) : kind === 'otel' ? <OtelViews tab={tab} views={state.views} onQuery={(expr) => api.action(sessionId, 'promql', { expr })} /> : <MeshViews tab={tab} views={state.views} onSend={runCmd} />}
            </div>
          </section>
        </div>
        {state.lab && tasksOpen && graded && (
          <SimLabTasksPanel lab={state.lab} title={goal.title} onCollapse={() => setTasksOpen(false)} testPrefix={kind} accent={theme.accent} border={theme.border} ink={theme.ink} />
        )}
      </div>
    </div>
  )
}
