import { useCallback, useEffect, useMemo, useState } from 'react'
import { CheckCircle2, ClipboardCheck, Info } from 'lucide-react'
import { wiresharkApi } from '../../api/wireshark'

/** Findings panel: what the learner concluded from the capture. Each slot is recorded in the engine, which compares it
 *  with what the capture actually shows when the lab is checked; nothing here reveals or validates the answer. */
export function FindingsPanel({ lab, sessionId, onChange }) {
  const [draft, setDraft] = useState({})
  const [err, setErr] = useState({})
  const [busy, setBusy] = useState('')
  const slots = useMemo(() => lab?.findings || [], [lab?.findings])
  const recorded = useMemo(() => lab?.recorded || {}, [lab?.recorded])

  useEffect(() => {
    setDraft((d) => {
      const next = { ...d }
      slots.forEach((s) => { if (next[s.id] === undefined && recorded[s.id] !== undefined) next[s.id] = String(recorded[s.id]) })
      return next
    })
  }, [slots, recorded])

  const save = useCallback(async (slot) => {
    setBusy(slot.id)
    setErr((e) => ({ ...e, [slot.id]: '' }))
    try {
      const res = await wiresharkApi.recordFinding(sessionId, slot.id, draft[slot.id] ?? '')
      if (res?.ok === false) setErr((e) => ({ ...e, [slot.id]: res.error || 'Not accepted' }))
      else if (onChange) await onChange()
    } catch {
      setErr((e) => ({ ...e, [slot.id]: 'Could not save this finding' }))
    } finally {
      setBusy('')
    }
  }, [sessionId, draft, onChange])

  if (!slots.length) return null
  return (
    <div className="ws-card mt-3 overflow-hidden" data-testid="ws-findings">
      <div className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider border-b flex items-center gap-1.5"
           style={{ color: 'var(--ws-muted)', borderColor: 'var(--ws-border)' }}>
        <ClipboardCheck size={12} /> Findings: what the capture shows
      </div>
      <div className="p-3 grid gap-3 md:grid-cols-2">
        {slots.map((s) => {
          const has = recorded[s.id] !== undefined
          return (
            <div key={s.id} data-testid={`ws-finding-${s.id}`} data-recorded={has ? 'true' : 'false'}>
              <label className="block text-[11px] mb-1" style={{ color: 'var(--ws-text)' }} htmlFor={`ws-f-${s.id}`}>
                {has && <CheckCircle2 size={11} className="inline mr-1" style={{ color: 'var(--ws-green)' }} aria-label="recorded" />}
                {s.label}
              </label>
              <div className="flex gap-2">
                {s.type === 'choice' ? (
                  <select id={`ws-f-${s.id}`} className="flex-1 min-w-0 rounded px-2 py-1.5 text-xs"
                    style={{ background: '#0b0f18', color: 'var(--ws-text)', border: '1px solid var(--ws-border)' }}
                    data-testid={`ws-finding-input-${s.id}`}
                    value={draft[s.id] ?? ''} onChange={(e) => setDraft({ ...draft, [s.id]: e.target.value })}>
                    <option value="">Select...</option>
                    {(s.options || []).map((o) => <option key={o.v} value={o.v}>{o.label}</option>)}
                  </select>
                ) : (
                  <input id={`ws-f-${s.id}`} className="flex-1 min-w-0 rounded px-2 py-1.5 text-xs ws-mono" spellCheck={false}
                    style={{ background: '#0b0f18', color: 'var(--ws-text)', border: '1px solid var(--ws-border)' }}
                    data-testid={`ws-finding-input-${s.id}`}
                    inputMode={s.type === 'int' ? 'numeric' : 'text'}
                    placeholder={s.type === 'ip' ? '10.0.0.1' : s.type === 'mac' ? 'aa:bb:cc:dd:ee:ff' : s.type === 'int' ? 'number' : ''}
                    value={draft[s.id] ?? ''} onChange={(e) => setDraft({ ...draft, [s.id]: e.target.value })}
                    onKeyDown={(e) => { if (e.key === 'Enter') save(s) }} />
                )}
                <button type="button" className="ws-btn" style={{ padding: '0.3rem 0.6rem' }} disabled={busy === s.id}
                  data-testid={`ws-finding-save-${s.id}`} onClick={() => save(s)}>
                  Record
                </button>
              </div>
              {err[s.id] && <div className="text-[11px] mt-1" style={{ color: 'var(--ws-red)' }}>{err[s.id]}</div>}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function LabNotice({ lab }) {
  if (!lab) return null
  return (
    <details className="ws-banner ws-banner-task" data-testid="ws-lab-notice" style={{ display: 'block' }}>
      <summary className="cursor-pointer text-xs flex items-center gap-1.5">
        <Info size={13} className="inline" /> Synthetic capture, taken at: {lab.capture_point}. How realistic is this?
      </summary>
      <ul className="list-disc pl-5 mt-2 text-xs space-y-1">
        {(lab.limitations || []).map((l) => <li key={l}>{l}</li>)}
      </ul>
    </details>
  )
}

const fmtBytes = (n) => Number(n).toLocaleString()

/** Statistics > Conversations, computed by the engine from the capture (A = first-seen sender). */
export function ConversationsDialog({ sessionId, displayFilter, onApplyFilter, onFollow, onClose, ModalShell }) {
  const [type, setType] = useState('tcp')
  const [limit, setLimit] = useState(false)
  const [rows, setRows] = useState(null)
  const [err, setErr] = useState('')

  const load = useCallback(async (t, l) => {
    setErr('')
    try {
      const res = await wiresharkApi.statsConversations(sessionId, t, l)
      if (res?.ok === false) { setErr(res.error || 'Could not compute conversations'); return }
      setRows(res.rows || [])
    } catch { setErr('Could not compute conversations') }
  }, [sessionId])

  useEffect(() => { load(type, limit) }, [load, type, limit])

  return (
    <ModalShell title="Conversations" onClose={onClose}>
      <div className="flex items-center gap-3 mb-3 text-xs flex-wrap">
        {['ipv4', 'tcp', 'udp'].map((t) => (
          <button key={t} type="button" data-testid={`ws-conv-tab-${t}`}
            className={`px-2 py-1 rounded border ${type === t ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300'}`}
            onClick={() => setType(t)}>{t === 'ipv4' ? 'IPv4' : t.toUpperCase()}</button>
        ))}
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={limit} onChange={(e) => setLimit(e.target.checked)} data-testid="ws-conv-limit" />
          Limit to display filter{displayFilter ? ` (${displayFilter})` : ''}
        </label>
      </div>
      {err && <p className="text-xs text-red-600 mb-2">{err}</p>}
      <div className="overflow-auto max-h-[55vh]">
        <table className="ws-light-table" data-testid="ws-conv-table" style={{ fontSize: '0.72rem' }}>
          <thead>
            <tr><th>Address A</th><th>Address B</th><th>Packets</th><th>Bytes</th>
              <th title="Packets A to B">Pkts A&rarr;B</th><th title="Bytes A to B">Bytes A&rarr;B</th>
              <th title="Packets B to A">Pkts B&rarr;A</th><th title="Bytes B to A">Bytes B&rarr;A</th><th>Start</th><th>Duration</th><th></th></tr>
          </thead>
          <tbody>
            {(rows || []).map((r) => (
              <tr key={`${r.a}-${r.a_port}-${r.b}-${r.b_port}-${r.stream}`}>
                <td className="font-mono">{r.a}{r.a_port != null ? `:${r.a_port}` : ''}</td>
                <td className="font-mono">{r.b}{r.b_port != null ? `:${r.b_port}` : ''}</td>
                <td>{r.packets}</td><td>{fmtBytes(r.bytes)}</td><td>{r.packets_ab}</td><td>{fmtBytes(r.bytes_ab)}</td>
                <td>{r.packets_ba}</td><td>{fmtBytes(r.bytes_ba)}</td>
                <td>{Number(r.rel_start).toFixed(2)}</td><td>{Number(r.duration).toFixed(2)}</td>
                <td className="whitespace-nowrap">
                  <button type="button" className="text-blue-600 mr-2" data-testid="ws-conv-apply" onClick={() => onApplyFilter(r.filter)}>Filter</button>
                  {r.stream != null && <button type="button" className="text-blue-600" onClick={() => onFollow(type, r.stream)}>Follow</button>}
                </td>
              </tr>
            ))}
            {rows && rows.length === 0 && <tr><td colSpan={11} className="text-slate-500">No conversations of this type in the capture.</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-500 mt-3">Bytes are frame lengths, as in Wireshark. Address A is whoever sent the first packet.</p>
    </ModalShell>
  )
}

/** Statistics > I/O Graph: packets or bytes per interval for a display filter, plotted from engine data. */
export function IoGraphDialog({ sessionId, initialFilter, onClose, ModalShell }) {
  const [filter, setFilter] = useState(initialFilter || '')
  const [interval, setIntervalSec] = useState('1')
  const [metric, setMetric] = useState('packets')
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')

  const plot = useCallback(async () => {
    setErr('')
    try {
      const res = await wiresharkApi.statsIoGraph(sessionId, { filter: filter.trim(), interval: Number(interval), metric })
      if (res?.ok === false) { setErr(res.error || 'Could not plot'); return }
      setData({ series: res.series || [], interval: Number(interval), metric, filter: filter.trim(), matched: (res.series || []).reduce((a, p) => a + (metric === 'packets' ? p.v : 0), 0) })
    } catch { setErr('Could not plot the graph') }
  }, [sessionId, filter, interval, metric])

  useEffect(() => { plot() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const series = data?.series || []
  const max = Math.max(1, ...series.map((p) => p.v))
  const W = 760
  const H = 200
  const barW = series.length ? Math.max(1, Math.min(14, (W - 50) / series.length - 1)) : 4
  const last = series.length ? series[series.length - 1].t + (data?.interval || 1) : 0
  return (
    <ModalShell title="I/O Graph" onClose={onClose}>
      <div className="flex flex-wrap items-end gap-3 mb-3 text-xs">
        <label className="flex-1 min-w-[220px]">Display filter
          <input className="mt-1 w-full border rounded px-2 py-1 font-mono" style={{ background: '#fff', color: '#111827' }} value={filter} spellCheck={false}
            data-testid="ws-io-filter" placeholder="empty = all captured packets"
            onChange={(e) => setFilter(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') plot() }} />
        </label>
        <label>Interval
          <select className="mt-1 block border rounded px-2 py-1 bg-white" value={interval} data-testid="ws-io-interval"
            onChange={(e) => setIntervalSec(e.target.value)}>
            {['0.1', '1', '10', '60'].map((v) => <option key={v} value={v}>{v} s</option>)}
          </select>
        </label>
        <label>Y axis
          <select className="mt-1 block border rounded px-2 py-1 bg-white" value={metric} onChange={(e) => setMetric(e.target.value)}>
            <option value="packets">Packets</option><option value="bytes">Bytes</option>
          </select>
        </label>
        <button type="button" className="ws-btn ws-btn-primary" data-testid="ws-io-plot" onClick={plot}>Plot</button>
      </div>
      {err && <p className="text-xs text-red-600 mb-2">{err}</p>}
      <svg viewBox={`0 0 ${W} ${H + 30}`} className="w-full bg-white border border-slate-300 rounded" role="img"
        aria-label={`I/O graph, ${data?.metric || 'packets'} per ${data?.interval || 1} seconds`} data-testid="ws-io-svg">
        <line x1="40" y1={H} x2={W - 5} y2={H} stroke="#94a3b8" />
        <line x1="40" y1="5" x2="40" y2={H} stroke="#94a3b8" />
        <text x="4" y="14" fontSize="10" fill="#475569">{max.toLocaleString()}</text>
        <text x="4" y={H} fontSize="10" fill="#475569">0</text>
        {series.map((p, i) => {
          const h = (p.v / max) * (H - 10)
          const x = 42 + i * ((W - 50) / Math.max(series.length, 1))
          return p.v > 0 ? <rect key={p.t} x={x} y={H - h} width={barW} height={h} fill="#2563eb"><title>{`t=${p.t}s: ${p.v}`}</title></rect> : null
        })}
        <text x="40" y={H + 16} fontSize="10" fill="#475569">0 s</text>
        <text x={W - 60} y={H + 16} fontSize="10" fill="#475569">{Math.round(last)} s</text>
      </svg>
      <p className="text-xs text-slate-500 mt-2" data-testid="ws-io-summary">
        {series.filter((p) => p.v > 0).length} of {series.length} intervals contain traffic{data?.filter ? ` (filter: ${data.filter})` : ''}.
      </p>
    </ModalShell>
  )
}
