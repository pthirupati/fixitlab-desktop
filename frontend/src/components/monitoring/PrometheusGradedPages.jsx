import { useCallback, useEffect, useMemo, useState } from 'react'
import { AlertTriangle, ChevronDown, ChevronRight, Play, RefreshCw } from 'lucide-react'
import { monitoringApi } from '../../api/monitoring'
import LabClockBar from './LabClockBar'

/** The Prometheus web UI pages for a GRADED lab. Every number and row comes from the world the lab's grader reads
 *  (running configuration, scraped series, evaluated rules): no sample data, no shortcut buttons. Reads only. */

const STATE_STYLE = {
  firing: 'bg-red-100 text-red-700', pending: 'bg-amber-100 text-amber-800', inactive: 'bg-green-100 text-green-700',
  up: 'bg-green-100 text-green-700', down: 'bg-red-100 text-red-700', ok: 'bg-green-100 text-green-700', err: 'bg-red-100 text-red-700',
  dropped: 'bg-gray-100 text-gray-600', active: 'bg-green-100 text-green-700',
}

function Badge({ state, children }) {
  return <span className={`inline-flex px-2 py-0.5 rounded text-[10px] font-bold uppercase ${STATE_STYLE[state] || 'bg-gray-100 text-gray-600'}`}>{children ?? state}</span>
}

function LabelChips({ labels }) {
  const entries = Object.entries(labels || {}).filter(([k]) => k !== '__name__')
  if (!entries.length) return <span className="text-gray-400">no labels</span>
  return (
    <span className="inline-flex flex-wrap gap-1">
      {entries.map(([k, v]) => <span key={k} className="px-1.5 py-0.5 rounded bg-sky-50 border border-sky-200 text-sky-800 font-mono text-[11px]">{k}="{v}"</span>)}
    </span>
  )
}

function Card({ title, right, children }) {
  return (
    <div className="mon-card !p-0 overflow-hidden bg-white !border-gray-200 mb-3">
      {(title || right) && (
        <div className="px-3 py-2 text-sm font-semibold text-gray-800 border-b border-gray-100 flex items-center justify-between gap-2">
          <span>{title}</span>{right}
        </div>
      )}
      {children}
    </div>
  )
}

const TH = 'px-3 py-2 text-left font-medium'

/* ── Graph page: Table and Graph tabs, honest about the lab's constant series ── */
const PALETTE = ['#e6522c', '#1f77b4', '#2ca02c', '#9467bd', '#8c564b', '#e377c2', '#17becf', '#bcbd22']

function FlatGraph({ rows }) {
  const series = rows.slice(0, 8).map((r, i) => ({ r, color: PALETTE[i % PALETTE.length], v: Number(r.value?.[1]) })).filter((s) => Number.isFinite(s.v))
  if (!series.length) return <div className="p-4 text-xs text-gray-500">The result cannot be drawn (no numeric samples).</div>
  const lo = Math.min(0, ...series.map((s) => s.v))
  const hi = Math.max(...series.map((s) => s.v), lo + 1e-9)
  const span = hi - lo || 1
  const W = 720, H = 180, padL = 56, padB = 22
  const y = (v) => 8 + (1 - (v - lo) / span) * (H - 8 - padB)
  const fmt = (v) => (Math.abs(v) >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : Math.abs(v) >= 1e3 ? `${(v / 1e3).toFixed(1)}k` : String(Number(v.toFixed(3))))
  return (
    <div className="p-3" data-testid="prom-graph">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Graph of the query result over the last hour">
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={padL} x2={W - 8} y1={y(lo + span * f)} y2={y(lo + span * f)} stroke="#e5e7eb" />
            <text x={padL - 6} y={y(lo + span * f) + 3} textAnchor="end" fontSize="10" fill="#6b7280">{fmt(lo + span * f)}</text>
          </g>
        ))}
        {['-1h', '-45m', '-30m', '-15m', 'now'].map((t, i) => (
          <text key={t} x={padL + (i / 4) * (W - padL - 8)} y={H - 6} textAnchor="middle" fontSize="10" fill="#6b7280">{t}</text>
        ))}
        {series.map((s) => <line key={JSON.stringify(s.r.metric)} x1={padL} x2={W - 8} y1={y(s.v)} y2={y(s.v)} stroke={s.color} strokeWidth="2" />)}
      </svg>
      <div className="mt-2 flex flex-col gap-1">
        {series.map((s) => (
          <div key={JSON.stringify(s.r.metric)} className="flex items-center gap-2 text-xs font-mono">
            <span className="inline-block w-3 h-3 rounded-sm" style={{ background: s.color }} />
            <span className="text-gray-700">{s.r.metric.__name__ || ''}{Object.keys(s.r.metric).filter((k) => k !== '__name__').length ? `{${Object.entries(s.r.metric).filter(([k]) => k !== '__name__').map(([k, v]) => `${k}="${v}"`).join(', ')}}` : ''}</span>
            <span className="ml-auto text-gray-500">{fmt(s.v)}</span>
          </div>
        ))}
        {rows.length > 8 && <div className="text-xs text-gray-500">Showing 8 of {rows.length} series.</div>}
      </div>
      <p className="mt-2 text-[11px] text-gray-500">Lab series are authored constants with no history, so every series is a flat line across the range.</p>
    </div>
  )
}

export function PromGraphPage({ sessionId, defaultExpr = 'up' }) {
  const [expr, setExpr] = useState(defaultExpr)
  const [result, setResult] = useState(null)
  const [running, setRunning] = useState(false)
  const [tab, setTab] = useState('table')
  const run = useCallback(async (q) => {
    setRunning(true)
    try {
      const res = await monitoringApi.query(sessionId, q ?? expr)
      setResult(res?.result || { status: 'error', error: 'no response' })
    } catch (e) {
      setResult({ status: 'error', error: e?.message || 'query failed' })
    } finally {
      setRunning(false)
    }
  }, [expr, sessionId])
  useEffect(() => { run(defaultExpr) }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const rows = result?.data?.result || []
  const scalar = result?.data?.resultType === 'scalar'
  return (
    <div className="space-y-3" data-testid="prom-graph-page">
      <div className="flex items-start gap-2">
        <textarea aria-label="PromQL expression" data-testid="prom-expr" rows={2} spellCheck={false} placeholder="Expression (press Shift+Enter for newlines)"
          className="mon-input flex-1 font-mono bg-white !text-gray-800 !border-gray-300" value={expr}
          onChange={(e) => setExpr(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); run() } }} />
        <button type="button" data-testid="prom-execute" className="mon-btn-primary" style={{ background: '#e6522c', color: '#fff' }} disabled={running} onClick={() => run()}>
          {running ? <RefreshCw size={14} className="animate-spin" /> : <Play size={14} />} Execute
        </button>
      </div>
      <div className="flex gap-1 border-b border-gray-200" role="tablist">
        {[['table', 'Table'], ['graph', 'Graph']].map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} data-testid={`prom-tab-${k}`} onClick={() => setTab(k)}
            className={`px-4 py-1.5 text-sm -mb-px border-b-2 ${tab === k ? 'border-[#e6522c] text-gray-900 font-semibold' : 'border-transparent text-gray-500 hover:text-gray-800'}`}>{label}</button>
        ))}
      </div>
      {result?.status === 'error' && <div className="text-red-600 text-xs p-3 font-mono bg-white border border-red-200 rounded" data-testid="prom-query-error">Error executing query: {result.error}</div>}
      {result && result.status !== 'error' && tab === 'graph' && <Card><FlatGraph rows={scalar ? [{ metric: {}, value: result.data.result }] : rows} /></Card>}
      {result && result.status !== 'error' && tab === 'table' && (
        <Card>
          {rows.length === 0 && !scalar ? (
            <div className="text-gray-500 text-xs p-4 flex items-center gap-2 justify-center" data-testid="prom-empty"><AlertTriangle size={14} /> Empty query result</div>
          ) : (
            <table className="w-full text-sm" data-testid="prom-result">
              <tbody>
                {scalar ? <tr><td className="px-3 py-2 font-mono text-xs">scalar</td><td className="px-3 py-2 text-right font-mono">{result.data.result[1]}</td></tr> : rows.slice(0, 100).map((row, i) => {
                  const { __name__, ...labels } = row.metric
                  const lbl = Object.entries(labels).map(([k, v]) => `${k}="${v}"`).join(', ')
                  return (
                    <tr key={i} className="border-t border-gray-100">
                      <td className="px-3 py-2 font-mono text-xs"><span className="text-[#e6522c]">{__name__ || ''}</span><span className="text-gray-500">{lbl ? `{${lbl}}` : ''}</span></td>
                      <td className="px-3 py-2 text-right font-mono text-green-700">{row.value[1]}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </div>
  )
}

/* ── Alerts page ── */
export function PromAlertsPage({ groups = [] }) {
  const [show, setShow] = useState({ inactive: true, pending: true, firing: true })
  const [annotations, setAnnotations] = useState(true)
  const [open, setOpen] = useState(() => new Set())
  const alertingGroups = useMemo(() => groups
    .map((g) => ({ ...g, rules: g.rules.filter((r) => r.kind === 'alert') }))
    .filter((g) => g.rules.length), [groups])
  const counts = useMemo(() => {
    const c = { inactive: 0, pending: 0, firing: 0 }
    alertingGroups.forEach((g) => g.rules.forEach((r) => { c[r.state] += 1 }))
    return c
  }, [alertingGroups])
  const toggle = (k) => setOpen((p) => { const n = new Set(p); if (n.has(k)) n.delete(k); else n.add(k); return n })
  return (
    <div data-testid="prom-alerts-page">
      <div className="flex items-center gap-4 mb-3 flex-wrap text-sm">
        {['inactive', 'pending', 'firing'].map((s) => (
          <label key={s} className="flex items-center gap-1.5 text-gray-700">
            <input type="checkbox" checked={show[s]} onChange={() => setShow((p) => ({ ...p, [s]: !p[s] }))} data-testid={`prom-filter-${s}`} />
            <span className="capitalize">{s}</span> <span className="text-gray-400">({counts[s]})</span>
          </label>
        ))}
        <label className="flex items-center gap-1.5 text-gray-700 ml-auto"><input type="checkbox" checked={annotations} onChange={() => setAnnotations((v) => !v)} /> Show annotations</label>
      </div>
      {alertingGroups.length === 0 && <Card><div className="p-4 text-sm text-gray-500">No alerting rules are loaded.</div></Card>}
      {alertingGroups.map((g) => {
        const key = `${g.file}/${g.name}`
        const isOpen = !open.has(key) // collapsed only when clicked
        const rules = g.rules.filter((r) => show[r.state])
        const worst = g.rules.some((r) => r.state === 'firing') ? 'firing' : g.rules.some((r) => r.state === 'pending') ? 'pending' : 'inactive'
        return (
          <Card key={key}>
            <button type="button" onClick={() => toggle(key)} className="w-full flex items-center gap-2 px-3 py-2 text-left text-sm font-semibold text-gray-800 hover:bg-gray-50">
              {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              <span className="font-mono text-xs text-gray-500">{g.file.replace('/etc/prometheus/', '')} &gt;</span> <span className="font-mono">{g.name}</span>
              <span className="ml-auto"><Badge state={worst} /></span>
            </button>
            {isOpen && rules.map((r) => (
              <div key={r.name} className="border-t border-gray-100 px-3 py-2" data-testid={`prom-rule-${r.name}`}>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-sm font-semibold text-gray-900">{r.name}</span> <Badge state={r.state} />{r.health === 'err' && <Badge state="err">rule error</Badge>}
                </div>
                <pre className="mt-1 text-xs font-mono bg-gray-50 border border-gray-100 rounded p-2 overflow-x-auto whitespace-pre-wrap text-gray-700">{`alert: ${r.name}\nexpr: ${r.expr}\nfor: ${r.for}${Object.keys(r.labels).length ? `\nlabels: ${JSON.stringify(r.labels)}` : ''}${annotations && Object.keys(r.annotations).length ? `\nannotations: ${JSON.stringify(r.annotations)}` : ''}`}</pre>
                {r.error && <div className="text-xs text-red-600 font-mono mt-1">{r.error}</div>}
                {r.alerts.length > 0 && (
                  <table className="w-full text-xs mt-2">
                    <thead><tr className="bg-gray-50 text-gray-500"><th className={TH}>Labels</th><th className={TH}>State</th><th className={TH}>Active since</th><th className={TH}>Value</th><th className={TH}>Alertmanager</th></tr></thead>
                    <tbody>
                      {r.alerts.map((a, i) => (
                        <tr key={i} className="border-t border-gray-100 align-top">
                          <td className="px-3 py-1.5"><LabelChips labels={a.labels} />{annotations && a.annotations?.summary && <div className="text-gray-600 mt-1">{a.annotations.summary}</div>}</td>
                          <td className="px-3 py-1.5"><Badge state={a.state} /></td>
                          <td className="px-3 py-1.5 font-mono text-gray-500">{a.active_since}</td>
                          <td className="px-3 py-1.5 font-mono">{a.value}</td>
                          <td className="px-3 py-1.5 text-gray-600" data-testid={`prom-delivery-${r.name}`}>{a.delivery?.state}: {a.delivery?.detail}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            ))}
            {isOpen && rules.length === 0 && <div className="px-3 py-3 text-xs text-gray-500 border-t border-gray-100">No rules match the state filter.</div>}
          </Card>
        )
      })}
    </div>
  )
}

/* ── Status > Rules ── */
export function PromRulesPage({ groups = [] }) {
  return (
    <div data-testid="prom-rules-page">
      {groups.length === 0 && <Card><div className="p-4 text-sm text-gray-500">No rule groups are loaded.</div></Card>}
      {groups.map((g) => (
        <Card key={`${g.file}/${g.name}`} title={<span><span className="font-mono">{g.name}</span> <span className="text-xs text-gray-500 font-normal">{g.file} · every {g.interval}</span></span>}>
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50 text-gray-500 text-xs"><th className={TH}>Rule</th><th className={TH}>Health</th><th className={TH}>Series</th></tr></thead>
            <tbody>
              {g.rules.map((r) => (
                <tr key={r.name} className="border-t border-gray-100 align-top">
                  <td className="px-3 py-2"><div className="text-xs"><span className="text-gray-500">{r.kind === 'record' ? 'record' : 'alert'}:</span> <span className="font-mono font-semibold">{r.name}</span></div>
                    <pre className="text-xs font-mono text-gray-600 whitespace-pre-wrap">{`expr: ${r.expr}${r.kind === 'alert' ? `\nfor: ${r.for}` : ''}`}</pre>
                    {r.error && <div className="text-xs text-red-600 font-mono">{r.error}</div>}</td>
                  <td className="px-3 py-2"><Badge state={r.health === 'ok' ? 'ok' : 'err'}>{r.health === 'ok' ? 'ok' : 'err'}</Badge></td>
                  <td className="px-3 py-2 font-mono text-xs">{r.samples}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ))}
    </div>
  )
}

/* ── Status > Targets ── */
export function PromTargetsPage({ targets = [] }) {
  const [onlyUnhealthy, setOnlyUnhealthy] = useState(false)
  const jobs = useMemo(() => {
    const by = {}
    targets.forEach((t) => { (by[t.job] ||= []).push(t) })
    return Object.entries(by)
  }, [targets])
  return (
    <div data-testid="prom-targets-page">
      <div className="flex items-center gap-3 mb-3 text-sm">
        <div className="flex border border-gray-300 rounded overflow-hidden">
          {[['all', 'All'], ['unhealthy', 'Unhealthy']].map(([k, l]) => (
            <button key={k} type="button" onClick={() => setOnlyUnhealthy(k === 'unhealthy')} data-testid={`prom-targets-${k}`}
              className={`px-3 py-1 text-xs ${(k === 'unhealthy') === onlyUnhealthy ? 'bg-gray-800 text-white' : 'bg-white text-gray-700'}`}>{l}</button>
          ))}
        </div>
      </div>
      {jobs.map(([job, rows]) => {
        const shown = rows.filter((t) => !onlyUnhealthy || t.health !== 'up')
        if (!shown.length) return null
        const up = rows.filter((t) => t.health === 'up').length
        return (
          <Card key={job} title={<span><span className="font-mono">{job}</span> <span className={`text-xs ml-2 ${up === rows.length ? 'text-green-700' : 'text-red-600'}`}>({up}/{rows.length} up)</span></span>}>
            <table className="w-full text-xs">
              <thead><tr className="bg-gray-50 text-gray-500"><th className={TH}>Endpoint</th><th className={TH}>State</th><th className={TH}>Labels</th><th className={TH}>Last scrape</th><th className={TH}>Error</th></tr></thead>
              <tbody>
                {shown.map((t) => (
                  <tr key={`${t.instance}-${t.scrape_url}`} className="border-t border-gray-100 align-top" data-testid={`prom-target-${t.job}-${t.instance}`}>
                    <td className="px-3 py-2 font-mono text-[#1d4ed8]">{t.scrape_url}</td>
                    <td className="px-3 py-2"><Badge state={t.health} /></td>
                    <td className="px-3 py-2"><LabelChips labels={t.labels} /></td>
                    <td className="px-3 py-2 text-gray-500">{t.scrape_duration_ms}ms · every {t.interval_s}s (timeout {t.timeout_s}s)</td>
                    <td className="px-3 py-2 text-red-600 font-mono">{t.last_error}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )
      })}
      {targets.length === 0 && <Card><div className="p-4 text-sm text-gray-500">No targets are configured.</div></Card>}
    </div>
  )
}

/* ── Status > Service Discovery ── */
export function PromServiceDiscoveryPage({ sd = [] }) {
  const [open, setOpen] = useState(() => new Set())
  const toggle = (k) => setOpen((p) => { const n = new Set(p); if (n.has(k)) n.delete(k); else n.add(k); return n })
  return (
    <div data-testid="prom-sd-page">
      {sd.length === 0 && <Card><div className="p-4 text-sm text-gray-500">No scrape jobs are configured.</div></Card>}
      {sd.map((j) => {
        const active = j.targets.filter((t) => t.state === 'active').length
        const isOpen = open.has(j.job)
        return (
          <Card key={j.job}>
            <button type="button" onClick={() => toggle(j.job)} className="w-full flex items-center gap-2 px-3 py-2 text-left text-sm hover:bg-gray-50" data-testid={`prom-sd-${j.job}`}>
              {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              <span className="font-mono font-semibold">{j.job}</span>
              <span className="ml-auto text-xs text-gray-500">{active} / {j.targets.length} active targets{j.dropped ? `, ${j.dropped} dropped` : ''}</span>
            </button>
            {(j.errors || []).map((e) => <div key={e} className="px-3 py-2 text-xs text-red-600 font-mono border-t border-red-100 bg-red-50" data-testid="prom-sd-error">{e}</div>)}
            {isOpen && (
              <table className="w-full text-xs border-t border-gray-100">
                <thead><tr className="bg-gray-50 text-gray-500"><th className={TH}>Discovered labels</th><th className={TH}>Target labels</th></tr></thead>
                <tbody>
                  {j.targets.map((t, i) => (
                    <tr key={i} className="border-t border-gray-100 align-top">
                      <td className="px-3 py-2"><span className="inline-flex flex-wrap gap-1">{Object.entries(t.discovered || {}).map(([k, v]) => <span key={k} className="px-1.5 py-0.5 rounded bg-gray-50 border border-gray-200 font-mono text-[11px]">{k}="{v}"</span>)}</span></td>
                      <td className="px-3 py-2">{t.state === 'dropped' ? <Badge state="dropped">Dropped</Badge> : <LabelChips labels={t.target_labels} />}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        )
      })}
    </div>
  )
}

/* ── Status > Configuration ── */
export function PromConfigPage({ yaml, onReload }) {
  return (
    <Card title="Configuration" right={<button type="button" className="px-2 py-1 rounded border border-gray-200 text-xs text-gray-700 hover:bg-gray-50 flex items-center gap-1" onClick={onReload}><RefreshCw size={12} /> Refresh</button>}>
      <p className="px-4 pt-3 text-xs text-gray-500">The configuration Prometheus is running right now. An edited file shows up here only after a successful reload.</p>
      <pre className="p-4 text-xs font-mono text-gray-700 overflow-x-auto whitespace-pre" data-testid="prom-config-yaml">{yaml}</pre>
    </Card>
  )
}

/* ── Status > Runtime & Build ── */
export function PromRuntimePage({ runtime = {}, prom = {} }) {
  const rows = [
    ['Version', runtime.version], ['Start time', runtime.start_time], ['Storage retention', runtime.storage_retention],
    ['Head series', Number(runtime.head_series || 0).toLocaleString()],
    ['Configuration reload', runtime.last_reload_ok ? `Successful at ${runtime.last_reload_at}` : `FAILED: ${runtime.last_reload_error}`],
    ['Scrape interval (global)', prom.scrape_interval], ['Evaluation interval (global)', prom.evaluation_interval],
  ]
  return (
    <div data-testid="prom-runtime-page">
      <Card title="Runtime Information">
        <table className="w-full text-sm"><tbody>
          {rows.map(([k, v]) => <tr key={k} className="border-t border-gray-100 first:border-0"><td className="px-3 py-2 text-gray-500 w-64">{k}</td><td className={`px-3 py-2 font-mono text-xs ${String(v).startsWith('FAILED') ? 'text-red-600' : ''}`}>{v}</td></tr>)}
        </tbody></table>
      </Card>
      <Card title="Remote write">
        {(prom.remote_write || []).length === 0 ? <div className="px-3 py-3 text-xs text-gray-500">No remote_write is configured.</div> : (
          <table className="w-full text-xs">
            <thead><tr className="bg-gray-50 text-gray-500"><th className={TH}>Endpoint</th><th className={TH}>State</th><th className={TH}>Series sent</th><th className={TH}>Last error</th></tr></thead>
            <tbody>
              {prom.remote_write.map((rw) => (
                <tr key={rw.url} className="border-t border-gray-100 align-top" data-testid={`prom-rw-${rw.name}`}>
                  <td className="px-3 py-2 font-mono">{rw.url}</td><td className="px-3 py-2"><Badge state={rw.health} /></td>
                  <td className="px-3 py-2 font-mono">{rw.health === 'up' ? rw.series_shipped : 0}</td><td className="px-3 py-2 text-red-600 font-mono">{rw.error}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  )
}

/* ── Status > TSDB Status ── */
export function PromTsdbPage({ tsdb = {} }) {
  const table = (title, head, rows) => (
    <Card title={title}>
      <table className="w-full text-sm">
        <thead><tr className="bg-gray-50 text-gray-500 text-xs"><th className={TH}>{head[0]}</th><th className="px-3 py-2 text-right font-medium">{head[1]}</th></tr></thead>
        <tbody>{(rows || []).map(([k, v]) => <tr key={k} className="border-t border-gray-100"><td className="px-3 py-2 font-mono text-xs">{k}</td><td className="px-3 py-2 text-right font-mono text-xs">{Number(v).toLocaleString()}</td></tr>)}</tbody>
      </table>
    </Card>
  )
  return (
    <div data-testid="prom-tsdb-page">
      <Card title="Head Stats">
        <table className="w-full text-sm"><tbody>
          <tr><td className="px-3 py-2 text-gray-500 w-64">Number of series</td><td className="px-3 py-2 font-mono text-xs" data-testid="prom-head-series">{Number(tsdb.head_series || 0).toLocaleString()}</td></tr>
          <tr className="border-t border-gray-100"><td className="px-3 py-2 text-gray-500">Number of label pairs</td><td className="px-3 py-2 font-mono text-xs">{Number(tsdb.label_pairs || 0).toLocaleString()}</td></tr>
        </tbody></table>
      </Card>
      <div className="grid lg:grid-cols-2 gap-3">
        {table('Top 10 series count by metric names', ['Name', 'Count'], tsdb.series_by_metric)}
        {table('Top 10 label names with value count', ['Name', 'Count'], tsdb.label_value_counts)}
      </div>
    </div>
  )
}

/* ── Status > Command-line flags ── */
export function PromFlagsPage({ flags = [] }) {
  const [q, setQ] = useState('')
  const rows = flags.filter((f) => !q.trim() || `${f.flag || f.name} ${f.value}`.toLowerCase().includes(q.trim().toLowerCase()))
  return (
    <div data-testid="prom-flags-page">
      <div className="flex justify-end mb-2"><input aria-label="Filter by flag name" className="mon-input bg-white !text-gray-800 !w-64" placeholder="Filter by flag name" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <Card>
        <table className="w-full text-sm"><tbody>
          {rows.map((f) => <tr key={f.flag || f.name} className="border-t border-gray-100 first:border-0"><td className="px-3 py-2 font-mono text-xs">{f.flag || f.name}</td><td className="px-3 py-2 font-mono text-xs text-gray-600">{String(f.value)}</td></tr>)}
          {rows.length === 0 && <tr><td className="px-3 py-6 text-center text-xs text-gray-400">No flags match.</td></tr>}
        </tbody></table>
      </Card>
    </div>
  )
}

/** Router for a graded lab: which Prometheus page is shown for the top-nav selection. */
export default function PrometheusGradedPages(props) {
  return (
    <div>
      <LabClockBar state={props.state} sessionId={props.sessionId} onReload={props.onReload} light />
      <PromPage {...props} />
    </div>
  )
}

function PromPage({ state, sessionId, activeNav, statusSub, defaultExpr, onReload }) {
  const prom = state.prometheus || {}
  const nav = activeNav || 'graph'
  if (nav === 'alerts') return <PromAlertsPage groups={prom.rule_groups} />
  if (nav === 'help') {
    return <Card><div className="p-4 text-sm text-gray-700"><p className="font-semibold mb-2">Prometheus</p><p>Graph runs PromQL against the lab's series. Alerts shows the loaded alerting rules and where active alerts go. Status shows targets, rules, service discovery, the running configuration and TSDB statistics.</p></div></Card>
  }
  if (nav === 'status') {
    if (statusSub === 'rules') return <PromRulesPage groups={prom.rule_groups} />
    if (statusSub === 'configuration') return <PromConfigPage yaml={prom.config_yaml} onReload={onReload} />
    if (statusSub === 'service-discovery') return <PromServiceDiscoveryPage sd={prom.service_discovery} />
    if (statusSub === 'runtime') return <PromRuntimePage runtime={prom.runtime} prom={prom} />
    if (statusSub === 'tsdb') return <PromTsdbPage tsdb={prom.tsdb_status} />
    if (statusSub === 'flags') return <PromFlagsPage flags={state.prom_flags || []} />
    return <PromTargetsPage targets={prom.targets} />
  }
  return <PromGraphPage sessionId={sessionId} defaultExpr={defaultExpr} />
}
