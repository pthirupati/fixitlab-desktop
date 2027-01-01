import { useState } from 'react'
import { SimDataTable, SimStatusBadge } from '../sim/shared'
import { socApi } from '../../api/soc'

// Posture overview, correlation rules, UEBA, PAM, firewall CLI, network detection and cloud compliance. Everything shown
// is computed by the engine (state.surfaces); the controls send one action each.

export function isReport(rows) {
  return Array.isArray(rows) && rows.length > 0 && rows.every((r) => r && r.message === undefined)
}

export function ReportTable({ rows }) {
  const columns = [...new Set(rows.flatMap((r) => Object.keys(r)))].filter((k) => k !== 'id')
  return (
    <SimDataTable variant="dark" rowKey="__row" rows={rows.map((r, i) => ({ ...r, __row: i }))}
      columns={columns.map((k) => ({ key: k, label: k, sortable: true }))} searchKeys={columns} />
  )
}

// Equirectangular projection into a 360 x 180 box.
const point = (p) => ({ x: p.lon + 180, y: 90 - p.lat })

function ThreatMap({ map }) {
  const placed = (map?.points || []).filter((p) => p.lat !== undefined)
  const home = map?.site ? point(map.site) : null
  return (
    <div className="soc-panel p-3 space-y-2">
      <div className="text-xs font-semibold">Threat map</div>
      <svg viewBox="0 0 360 180" role="img" aria-label="Threat map of outside sources" className="w-full max-h-64 bg-[#0a0c12]">
        {[60, 120, 180, 240, 300].map((x) => <line key={x} x1={x} y1="0" x2={x} y2="180" stroke="#232838" strokeWidth="0.5" />)}
        {[45, 90, 135].map((y) => <line key={y} x1="0" y1={y} x2="360" y2={y} stroke="#232838" strokeWidth="0.5" />)}
        {home && placed.map((p) => {
          const at = point(p)
          return (
            <g key={p.ip}>
              <line x1={at.x} y1={at.y} x2={home.x} y2={home.y} stroke={p.blocked ? '#64748b' : '#ef4444'} strokeWidth="0.6" strokeDasharray={p.blocked ? '2 2' : undefined} />
              <circle cx={at.x} cy={at.y} r={2 + Math.min(3, p.alerts)} fill={p.blocked ? '#64748b' : '#ef4444'}><title>{`${p.ip} ${p.place}`}</title></circle>
            </g>
          )
        })}
        {home && <rect x={home.x - 3} y={home.y - 3} width="6" height="6" fill="#22c55e"><title>{map.site.name}</title></rect>}
      </svg>
      <p className="text-[10px] text-slate-500">{map?.note}</p>
      <SimDataTable variant="dark" rowKey="ip" rows={map?.points || []} searchKeys={['ip', 'place']} emptyMessage="No outside sources in the logs."
        columns={[
          { key: 'ip', label: 'Source' }, { key: 'place', label: 'Place' }, { key: 'alerts', label: 'Alerts', sortable: true },
          { key: 'events', label: 'Events', sortable: true }, { key: 'blocked', label: 'Blocked', render: (r) => (r.blocked ? 'yes' : 'no') },
        ]} />
    </div>
  )
}

function Overview({ sf }) {
  const top = Math.max(1, ...(sf.heatmap || []).map((h) => h.count))
  return (
    <div className="space-y-3">
      <h2 className="soc-h">Security overview</h2>
      <ThreatMap map={sf.threat_map} />
      <div className="soc-panel p-3 space-y-2">
        <div className="text-xs font-semibold">MITRE ATT&CK heatmap (from correlation results)</div>
        <div className="flex flex-wrap gap-2" data-testid="soc-heatmap">
          {(sf.heatmap || []).map((h) => (
            <div key={h.technique} title={h.rules.join(', ')} className="rounded px-2 py-1 text-xs border border-red-900"
              style={{ background: `rgba(239,68,68,${0.15 + 0.6 * (h.count / top)})` }}>
              {h.technique} · {h.count}
            </div>
          ))}
          {(sf.heatmap || []).length === 0 && <span className="text-xs text-slate-500">No technique has matching events.</span>}
        </div>
      </div>
      <div className="soc-panel p-3 space-y-1">
        <div className="text-xs font-semibold">Live feed</div>
        {(sf.feed || []).map((row, i) => (
          <div key={i} className="soc-log-row">
            <span className="soc-log-time">{row.kind === 'alert' ? `alert ${row.source}` : row.time}</span>
            <span className="soc-log-host">{row.host}</span>
            <span className="soc-log-msg">{row.text}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function Correlation({ sf, st, act, busy }) {
  const [onlyHits, setOnlyHits] = useState(false)
  const rules = (sf.correlation || []).filter((r) => !onlyHits || r.hits.length)
  return (
    <div className="space-y-3">
      <h2 className="soc-h">Correlation rules ({(sf.correlation || []).length})</h2>
      <label className="text-xs flex items-center gap-2"><input type="checkbox" checked={onlyHits} onChange={(e) => setOnlyHits(e.target.checked)} /> Only rules with results</label>
      <SimDataTable variant="dark" rows={rules} searchKeys={['id', 'name', 'technique', 'severity']} pageSize={15}
        expandRow={(r) => (
          <div className="text-xs space-y-1 p-2">
            <div className="font-mono">{r.query}</div>
            <div>{r.by.length ? `grouped by ${r.by.join(', ')}; ` : ''}threshold {r.threshold}{r.distinct ? ` distinct ${r.distinct}` : ''}{r.window ? ` in ${r.window} min` : ''}</div>
            {r.hits.map((h, i) => <div key={i}>{h.key || 'match'}: {h.count} event(s) {h.first} to {h.last} on {h.hosts.join(', ')} ({h.ids.slice(0, 8).join(', ')})</div>)}
          </div>
        )}
        columns={[
          { key: 'id', label: 'Rule', sortable: true }, { key: 'name', label: 'Name' }, { key: 'severity', label: 'Severity' },
          { key: 'technique', label: 'Technique' },
          { key: 'results', label: 'Results', render: (r) => (r.enabled ? r.hits.length : 'disabled') },
          { key: 'actions', label: '', render: (r) => (
            <span className="flex gap-1">
              <button type="button" className="soc-btn-outline" disabled={busy} onClick={(e) => { e.stopPropagation(); act('corr_toggle', { rule_id: r.id, enabled: !r.enabled }) }}>{r.enabled ? 'Disable' : 'Enable'}</button>
              {!st.graded && r.hits.length > 0 && <button type="button" className="soc-btn-outline" disabled={busy} onClick={(e) => { e.stopPropagation(); act('corr_promote', { rule_id: r.id }) }}>Raise alert</button>}
            </span>
          ) },
        ]} />
    </div>
  )
}

function Ueba({ sf }) {
  return (
    <div className="space-y-3">
      <h2 className="soc-h">User and entity behaviour</h2>
      <p className="text-xs text-slate-400">Scores are additive rules over this session's logs; each reason is listed. A high score is a lead, not a verdict.</p>
      <SimDataTable variant="dark" rowKey="user" rows={sf.ueba || []} searchKeys={['user']} emptyMessage="No user activity in the logs."
        columns={[
          { key: 'user', label: 'User' }, { key: 'score', label: 'Risk score', sortable: true }, { key: 'events', label: 'Events' },
          { key: 'reasons', label: 'Why', render: (r) => r.reasons.join('; ') || 'nothing unusual' },
          { key: 'hosts', label: 'Hosts', render: (r) => r.hosts.join(', ') },
        ]} />
    </div>
  )
}

function Pam({ st, act, busy }) {
  const [target, setTarget] = useState('')
  const [reason, setReason] = useState('')
  const [approver, setApprover] = useState('')
  const [command, setCommand] = useState({})
  const targets = st.pam_targets || []
  const chosen = target || targets[0]?.name || ''
  return (
    <div className="space-y-3">
      <h2 className="soc-h">Privileged access</h2>
      <div className="soc-panel p-3 flex flex-wrap gap-2 items-center">
        <select className="soc-input" aria-label="Target" value={chosen} onChange={(e) => setTarget(e.target.value)}>
          {targets.map((t) => <option key={t.name} value={t.name}>{t.name} ({t.protocol}{t.dual_control ? ', approval needed' : ''})</option>)}
        </select>
        <input className="soc-input flex-1" aria-label="Business reason" placeholder="Business reason" value={reason} onChange={(e) => setReason(e.target.value)} />
        <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => act('pam_request', { target: chosen, reason })}>Request access</button>
        <button type="button" className="soc-btn-primary" disabled={busy} onClick={() => act('start_pam_session', { target: chosen })}>Connect via PSM</button>
      </div>
      <input className="soc-input" aria-label="Approver" placeholder="Approver name (not the requester)" value={approver} onChange={(e) => setApprover(e.target.value)} />
      <SimDataTable variant="dark" rows={st.pam_requests || []} searchKeys={['id', 'target', 'status']} emptyMessage="No access requests."
        columns={[
          { key: 'id', label: 'Request' }, { key: 'user', label: 'User' }, { key: 'target', label: 'Target' }, { key: 'reason', label: 'Reason' },
          { key: 'status', label: 'Status' }, { key: 'approver', label: 'Approver' },
          { key: 'actions', label: '', render: (r) => (r.status === 'Pending' ? (
            <span className="flex gap-1">
              <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => act('pam_decide', { id: r.id, decision: 'approve', approver })}>Approve</button>
              <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => act('pam_decide', { id: r.id, decision: 'deny', approver })}>Deny</button>
            </span>) : null) },
        ]} />
      <h3 className="soc-h">Recorded sessions</h3>
      {(st.pam_sessions || []).map((s) => (
        <div key={s.id} className="soc-panel p-3 space-y-1">
          <div className="flex justify-between flex-wrap gap-2 text-sm">
            <span>{s.id} · {s.user} to {s.target} ({s.protocol}) · flagged {s.suspicious}</span>
            <SimStatusBadge status={s.status === 'Active' ? 'warning' : 'success'} label={s.status} />
          </div>
          <div className="font-mono text-[11px] text-slate-300">
            {(s.recording || []).map((line, i) => <div key={i} className={line.risky ? 'text-red-300' : undefined}>{line.time} {line.text}</div>)}
          </div>
          {s.status === 'Active' && (
            <div className="flex gap-2">
              <input className="soc-input flex-1" aria-label={`Command in ${s.id}`} value={command[s.id] || ''} onChange={(e) => setCommand({ ...command, [s.id]: e.target.value })} />
              <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => { act('pam_command', { id: s.id, command: command[s.id] || '' }); setCommand({ ...command, [s.id]: '' }) }}>Send</button>
              <button type="button" className="soc-btn-danger" disabled={busy} onClick={() => act('end_pam_session', { id: s.id })}>Terminate</button>
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

function Firewall({ st, act, busy }) {
  const [line, setLine] = useState('')
  const fw = st.panos || { mode: 'operational', console: [], running: [] }
  const submit = (e) => {
    e.preventDefault()
    if (!line.trim()) return
    act('panos_cli', { line })
    setLine('')
  }
  return (
    <div className="space-y-3">
      <h2 className="soc-h">Firewall (modelled after PAN-OS)</h2>
      <SimDataTable variant="dark" rowKey="name" rows={fw.running.map((r, i) => ({ ...r, index: i + 1 }))} searchKeys={['name']}
        columns={[
          { key: 'index', label: '#' }, { key: 'name', label: 'Name' },
          ...['from', 'to', 'source', 'destination', 'application', 'service'].map((k) => ({ key: k, label: k, render: (r) => r[k].join(', ') })),
          { key: 'action', label: 'Action' },
          { key: 'profiles', label: 'Profiles', render: (r) => Object.entries(r.profiles || {}).map(([k, v]) => `${k}:${v}`).join(' ') || 'none' },
        ]} />
      <pre className="soc-panel p-3 text-[11px] font-mono whitespace-pre-wrap max-h-72 overflow-auto" data-testid="panos-console">
        {(fw.console.length ? fw.console : [{ prompt: '', line: '', output: 'Type help for the commands that are modelled.' }])
          .map((c, i) => <div key={i}>{c.prompt} {c.line}{'\n'}{c.output}</div>)}
      </pre>
      <form onSubmit={submit} className="flex gap-2 items-center">
        <span className="font-mono text-xs">PA-FW-01{fw.mode === 'configure' ? '#' : '>'}</span>
        <input className="soc-input flex-1 font-mono" aria-label="Firewall command" value={line} onChange={(e) => setLine(e.target.value)} />
        <button type="submit" className="soc-btn-primary" disabled={busy}>Run</button>
      </form>
    </div>
  )
}

function Network({ sf, st, act, busy }) {
  const [filter, setFilter] = useState('tcp and port 443')
  return (
    <div className="space-y-3">
      <h2 className="soc-h">Network detection</h2>
      <h3 className="soc-h">DNS analytics</h3>
      <SimDataTable variant="dark" rowKey="zone" rows={sf.dns || []} searchKeys={['zone', 'verdict']} emptyMessage="No DNS events."
        columns={[
          { key: 'zone', label: 'Zone' }, { key: 'queries', label: 'Queries', sortable: true }, { key: 'unique_names', label: 'Unique names' },
          { key: 'longest_label', label: 'Longest label' }, { key: 'entropy', label: 'Entropy' },
          { key: 'verdict', label: 'Verdict', render: (r) => (r.reasons.length ? `${r.verdict}: ${r.reasons.join(', ')}` : r.verdict) },
        ]} />
      <h3 className="soc-h">Flows</h3>
      <SimDataTable variant="dark" rowKey="__row" rows={(sf.flows || []).map((f, i) => ({ ...f, __row: i }))} searchKeys={['src', 'dst', 'port', 'action']} emptyMessage="No flows."
        columns={['time', 'src', 'dst', 'port', 'proto', 'bytes', 'action'].map((k) => ({ key: k, label: k, sortable: true }))} />
      <h3 className="soc-h">Packet capture</h3>
      <div className="flex gap-2">
        <input className="soc-input flex-1 font-mono" aria-label="Capture filter" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <button type="button" className="soc-btn-primary" disabled={busy} onClick={() => act('start_pcap', { filter })}>Start capture</button>
      </div>
      {(st.packet_captures || []).map((c) => (
        <div key={c.id} className="soc-panel p-3 text-xs space-y-1">
          <div className="flex justify-between gap-2 flex-wrap">
            <span>{c.id} · {c.iface} · {c.filter || 'no filter'} · {c.status} · {c.packets} packets, {c.bytes} bytes</span>
            {c.status === 'Capturing' && <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => act('stop_pcap', { id: c.id })}>Stop</button>}
          </div>
          <div className="font-mono text-[11px]">
            {(c.rows || []).map((f, i) => <div key={i}>{f.time} {f.proto} {f.src} &gt; {f.dst}:{f.port} {f.bytes}</div>)}
          </div>
        </div>
      ))}
    </div>
  )
}

function Cloud({ sf, act, busy }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="soc-h">Cloud posture and compliance</h2>
        <button type="button" className="soc-btn-primary" disabled={busy} onClick={() => act('run_compliance_check', {})}>Run assessment</button>
      </div>
      <SimDataTable variant="dark" rows={sf.frameworks || []} searchKeys={['name']}
        columns={[
          { key: 'name', label: 'Framework' }, { key: 'score_pct', label: 'Score %', sortable: true },
          { key: 'passed', label: 'Passed', render: (r) => `${r.passed} of ${r.total} checks` },
          { key: 'failing_controls', label: 'Failing controls', render: (r) => r.failing_controls.join(', ') || 'none' },
        ]} />
      <SimDataTable variant="dark" rows={sf.findings || []} searchKeys={['id', 'provider', 'title', 'status']} pageSize={15}
        columns={[
          { key: 'check', label: 'Check' }, { key: 'provider', label: 'Cloud' }, { key: 'resource', label: 'Resource' }, { key: 'title', label: 'Finding' },
          { key: 'severity', label: 'Severity' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'PASS' ? 'success' : 'error'} label={r.status} /> },
          { key: 'actions', label: '', render: (r) => (r.status === 'FAIL' ? <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => act('cspm_remediate', { id: r.id })}>{r.fix}</button> : null) },
        ]} />
      <h3 className="soc-h">Entitlements (CIEM)</h3>
      <SimDataTable variant="dark" rowKey="name" rows={sf.entitlements || []} searchKeys={['name', 'provider']}
        columns={[
          { key: 'name', label: 'Identity' }, { key: 'provider', label: 'Cloud' },
          { key: 'granted', label: 'Granted', render: (r) => r.granted.join(', ') },
          { key: 'unused', label: 'Unused 90 days', render: (r) => (
            <span className="flex flex-wrap gap-1">
              {r.unused.map((p) => <button key={p} type="button" className="soc-btn-outline" disabled={busy} onClick={() => act('ciem_revoke', { identity: r.name, permission: p })}>Remove {p}</button>)}
              {r.unused.length === 0 && 'none'}
            </span>
          ) },
        ]} />
    </div>
  )
}

const PAGES = { overview: Overview, correlation: Correlation, ueba: Ueba, pam: Pam, firewall: Firewall, ndr: Network, cspm: Cloud }

export function renderSocSurfacePage({ nav, st, sessionId, busy, run }) {
  const Page = PAGES[nav]
  if (!Page) return null
  const act = (action, payload) => run(() => socApi.action(sessionId, action, payload))
  return <Page sf={st.surfaces || {}} st={st} act={act} busy={busy} />
}
