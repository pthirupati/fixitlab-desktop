import { useState } from 'react'

/**
 * GPU hall console for the graded dcgpu-* labs (backend dcgpu_engine.py / dcgpu_actions.py).
 *
 * MODELLED, not measured: there is no GPU hall behind this panel (see `hall.note`). The panel renders `hall` (the engine's
 * hall_snapshot), sends operator actions through `call(action, payload)` and prints the engine's answer verbatim: a refusal
 * is shown as the engine worded it (drain-before-reset, never pull a sled with live feeds, ...). There is no fix/inject
 * shortcut here on purpose; the engine refuses those in graded labs.
 */

const OK = { color: '#047857' }
const BAD = { color: '#b91c1c' }
const WARN = { color: '#b45309' }
const MONO = { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: '0.75rem' }
const BOX = { border: '1px solid #d6d3d1', borderRadius: 8, padding: '8px 10px', background: '#fff' }

export const FM_OPS = ['install_matching', 'start', 'restart', 'stop']
export const FW_COMPONENTS = ['gpu_vbios', 'nvswitch', 'hmc', 'bmc']
export const READ_ACTIONS = [
  ['dcgm_health', 'DCGM health'], ['xid_log', 'XID log'], ['nvlink_status', 'NVLink status'], ['topology', 'NVSwitch topology'],
  ['fw_inventory', 'Firmware inventory'], ['job_impact', 'Job impact'], ['status', 'Hall status'],
]

function Pill({ ok, children, testid }) {
  return <span data-testid={testid} className={`dc-status-chip ${ok ? 'dc-chip-ok' : 'dc-chip-bad'}`}>{children}</span>
}

function GpuCell({ node, idx, fault }) {
  const bad = Boolean(fault)
  return (
    <span data-testid={`gpu-cell-${node.id}-${idx}`} data-fault={fault ? fault.kind : ''} title={fault ? `XID ${fault.xid}: ${fault.kind} (${fault.severity})` : 'healthy'}
      style={{ ...MONO, display: 'inline-block', minWidth: 34, textAlign: 'center', padding: '3px 4px', borderRadius: 4,
        border: '1px solid ' + (bad ? '#fca5a5' : '#a7f3d0'), background: bad ? '#fef2f2' : '#ecfdf5', color: bad ? '#991b1b' : '#065f46' }}>
      G{idx}{bad ? ` x${fault.xid}` : ''}
    </span>
  )
}

function NodeCard({ node, faults, selected, onSelect, nvswitch }) {
  const mine = faults.filter((f) => f.node === node.id)
  const byGpu = Object.fromEntries(mine.filter((f) => f.gpu != null).map((f) => [f.gpu, f]))
  const fm = node.fabric_manager || {}
  return (
    <div data-testid={`gpu-node-${node.id}`} data-selected={selected ? 'true' : 'false'}
      style={{ ...BOX, borderColor: selected ? '#c2410c' : '#d6d3d1', borderWidth: selected ? 2 : 1 }}>
      <div style={{ display: 'flex', gap: 6, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <strong>{node.id}</strong>
        <span className="dc-muted">{node.rack} U{node.u}</span>
        <Pill ok={node.power === 'on'} testid={`gpu-node-power-${node.id}`}>power {node.power}</Pill>
        <Pill ok={node.sched === 'idle'} testid={`gpu-node-sched-${node.id}`}>sched {node.sched}</Pill>
        {node.sled !== 'in' && <Pill ok={false}>sled {node.sled}</Pill>}
        <button type="button" className="dc-btn-outline dc-btn-xs" style={{ marginLeft: 'auto' }} data-testid={`gpu-select-${node.id}`}
          onClick={() => onSelect(node.id)}>{selected ? 'Selected' : 'Select'}</button>
      </div>
      <div style={{ display: 'flex', gap: 3, flexWrap: 'wrap', margin: '6px 0' }}>
        {Array.from({ length: node.gpus || 8 }, (_, i) => <GpuCell key={i} node={node} idx={i} fault={byGpu[i]} />)}
      </div>
      <div style={{ fontSize: 12, display: 'flex', gap: 10, flexWrap: 'wrap' }}>
        <span data-testid={`gpu-nvlink-${node.id}`} style={node.nvlink_active ? OK : BAD}>NVLink {node.nvlink_active ? 'all links active' : 'DEGRADED'}</span>
        <span style={fm.running ? OK : BAD}>fabric manager {fm.running ? 'running' : 'NOT running'} ({fm.installed || '?'} vs driver {node.driver})</span>
        <span>GPUs ok {node.gpus_ok}/{node.gpus}</span>
        <span style={node.max_temp_c >= 85 ? BAD : undefined}>max {node.max_temp_c} C</span>
        <span>{node.kw} kW</span>
      </div>
      {nvswitch && <div style={{ fontSize: '0.75rem' }} className="dc-muted">NVSwitch: {nvswitch}</div>}
      {(node.fw_skew || []).length > 0 && (
        <div data-testid={`gpu-skew-${node.id}`} style={{ fontSize: 12, ...WARN }}>firmware skew: {node.fw_skew.join('; ')}</div>
      )}
    </div>
  )
}

export default function GpuHallPanel({ hall, busy = false, call, onClose }) {
  const nodes = hall?.nodes || []
  const [nid, setNid] = useState('')
  const sel = nodes.find((n) => n.id === nid) || nodes[0] || null
  const node = sel?.id || ''
  const [last, setLast] = useState(null)
  const [output, setOutput] = useState('')
  const [reason, setReason] = useState('')
  const [gpu, setGpu] = useState('0')
  const [level, setLevel] = useState('2')
  const [fm, setFm] = useState('install_matching')
  const [fw, setFw] = useState({ component: 'gpu_vbios', version: '' })
  const [fan, setFan] = useState('1')
  const [pl, setPl] = useState({ gpu: 'all', watts: '' })
  if (!hall) return null

  const go = async (action, payload = {}) => {
    const res = await call(action, payload)
    setLast({ action, ...(res || { ok: false, error: 'no response' }) })
    if (res?.output !== undefined && res.output !== '') setOutput(`$ ${action}\n${res.output}`)
    return res
  }
  const btn = (action, label, payload, extra = {}) => (
    <button key={extra.id || action} type="button" className={extra.primary ? 'dc-btn-primary dc-btn-xs' : 'dc-btn-outline dc-btn-xs'} disabled={busy || extra.disabled}
      data-testid={`gpu-act-${extra.id || action}`} onClick={() => go(action, payload)}>{label}</button>
  )
  const faults = hall.faults || []
  const row = { display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap', marginTop: 6 }
  return (
    <section data-testid="gpu-hall" className="dc-twin-panel dc-light-panel" style={{ minWidth: 0 }}>
      <div className="dc-twin-toolbar">
        <span className="dc-twin-title">GPU hall</span>
        <span className="dc-muted" data-testid="gpu-hall-note" style={{ fontSize: '0.75rem' }}>{hall.note || 'Modelled: no GPU hall exists behind this lab.'}</span>
        {onClose && <button type="button" className="dc-btn-outline dc-btn-xs" onClick={onClose} aria-label="Close GPU hall">Close</button>}
      </div>
      <div style={{ fontSize: 12, display: 'flex', gap: 10, flexWrap: 'wrap' }} data-testid="gpu-totals">
        <span>GPUs {hall.totals?.gpus_ok}/{hall.totals?.gpus}</span>
        <span>jobs running {hall.totals?.jobs_running}</span>
        <span style={hall.totals?.jobs_failed ? BAD : undefined}>jobs failed {hall.totals?.jobs_failed}</span>
        <span>faults {hall.totals?.faults}</span>
        <span>{hall.totals?.load_kw} kW</span>
      </div>

      {last && (
        <div data-testid="gpu-last-result" data-ok={last.ok === false ? 'false' : 'true'} role="status"
          style={{ ...BOX, marginTop: 6, borderColor: last.ok === false ? '#fecaca' : '#a7f3d0', background: last.ok === false ? '#fef2f2' : '#ecfdf5' }}>
          <strong style={last.ok === false ? BAD : OK}>{last.ok === false ? 'Refused' : 'Done'}</strong> <span style={MONO}>{last.action}</span>:{' '}
          <span data-testid="gpu-last-result-text">{last.ok === false ? last.error : last.message}</span>
        </div>
      )}

      <div className="dc-drawer-label mt-2">Racks</div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {(hall.racks || []).map((r) => (
          <div key={r.id} data-testid={`gpu-rack-${r.id}`} style={{ ...BOX, fontSize: 12 }}>
            <strong>{r.id}</strong> <span className="dc-muted">{r.name}</span>
            <div>load {r.load_kw} kW · inlet {r.inlet_c} C</div>
            <div style={r.over_pdu ? BAD : undefined}>PDU {r.pdu_pct}% of {r.pdu_kw} kW{r.over_pdu ? ' OVER' : ''}</div>
            <div style={r.over_cooling ? BAD : undefined}>cooling {r.cooling_pct}% of {r.cooling_kw} kW{r.over_cooling ? ' OVER' : ''}</div>
            {btn('rack_power', 'Rack power', { rack: r.id }, { id: `rack_power-${r.id}` })}
          </div>
        ))}
      </div>

      <div className="dc-drawer-label mt-2">8-GPU nodes</div>
      <div style={{ display: 'grid', gap: 8, gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))' }}>
        {nodes.map((n) => <NodeCard key={n.id} node={n} faults={faults} selected={n.id === node} onSelect={setNid} />)}
      </div>

      <div className="dc-drawer-label mt-2">Faults</div>
      {faults.length === 0 && <p className="dc-muted" data-testid="gpu-no-faults">No GPU, node or fan faults reported.</p>}
      {faults.map((f, i) => (
        <div key={i} data-testid="gpu-fault" style={{ fontSize: 12 }}>
          <span style={f.severity === 'critical' ? BAD : WARN}>{f.severity}</span> {f.node}{f.gpu != null ? ` GPU${f.gpu}` : ''} {f.kind}
          {f.xid ? ` (XID ${f.xid})` : ''} <span className="dc-muted">suggested: {f.action}</span>
        </div>
      ))}

      <div className="dc-drawer-label mt-2">Jobs</div>
      {(hall.jobs || []).map((j) => (
        <div key={j.id} data-testid={`gpu-job-${j.id}`} data-state={j.state} style={{ fontSize: 12, display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginTop: 2 }}>
          <strong style={MONO}>{j.id}</strong> {j.name} {j.prod && <span className="dc-topology-chip">prod</span>}
          <span style={j.state === 'RUNNING' ? OK : j.state === 'FAILED' ? BAD : WARN}>{j.state}</span>
          <span className="dc-muted">{j.gpus} GPUs on {(j.nodes || []).join(', ')} · throughput {j.throughput}</span>
          {j.fail_reason && <span style={BAD}>{j.fail_reason}</span>}
          {btn('requeue_job', 'Requeue', { job: j.id }, { id: `requeue_job-${j.id}` })}
        </div>
      ))}

      <div className="dc-drawer-label mt-2">Actions on node</div>
      <div style={row}>
        <select className="dc-input" aria-label="Node" value={node} onChange={(e) => setNid(e.target.value)} data-testid="gpu-node-select">
          {nodes.map((n) => <option key={n.id} value={n.id}>{n.id}</option>)}
        </select>
        {READ_ACTIONS.map(([a, label]) => btn(a, label, { node }, { id: a, disabled: !node }))}
        <select className="dc-input" aria-label="DCGM diag level" value={level} onChange={(e) => setLevel(e.target.value)}>
          <option value="1">level 1</option><option value="2">level 2</option><option value="3">level 3</option>
        </select>
        {btn('dcgm_diag', 'Run DCGM diag', { node, level: Number(level) }, { id: 'dcgm_diag', primary: true, disabled: !node })}
      </div>
      <div style={row}>
        <input className="dc-input" aria-label="Drain reason" placeholder="Drain reason (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
        {btn('drain_node', 'Drain', { node, reason }, { id: 'drain_node', primary: true, disabled: !node })}
        {btn('undrain_node', 'Return to service', { node }, { id: 'undrain_node', disabled: !node })}
      </div>
      <div style={row}>
        <select className="dc-input" aria-label="GPU index" value={gpu} onChange={(e) => setGpu(e.target.value)}>
          {Array.from({ length: 8 }, (_, i) => <option key={i} value={String(i)}>GPU{i}</option>)}
        </select>
        {btn('gpu_reset', 'Reset GPU', { node, gpu: Number(gpu) }, { id: 'gpu_reset', disabled: !node })}
        {btn('power_cycle_node', 'Power cycle', { node }, { id: 'power_cycle_node', disabled: !node })}
        {btn('power_off_node', 'Power off', { node }, { id: 'power_off_node', disabled: !node })}
        {btn('power_on_node', 'Power on', { node }, { id: 'power_on_node', disabled: !node })}
      </div>
      <div style={row}>
        {btn('loto', 'Apply LOTO', { node }, { id: 'loto', disabled: !node })}
        {btn('release_loto', 'Release LOTO', { node }, { id: 'release_loto', disabled: !node })}
        {btn('pull_sled', 'Pull sled', { node }, { id: 'pull_sled', disabled: !node })}
        {btn('insert_sled', 'Insert sled', { node }, { id: 'insert_sled', disabled: !node })}
        {btn('replace_baseboard', 'Replace baseboard', { node }, { id: 'replace_baseboard', disabled: !node })}
        {btn('tag_rma', 'Tag old board for RMA', { node }, { id: 'tag_rma', disabled: !node })}
      </div>
      <div style={row}>
        <select className="dc-input" aria-label="Firmware component" value={fw.component} onChange={(e) => setFw({ ...fw, component: e.target.value })}>
          {FW_COMPONENTS.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <input className="dc-input" aria-label="Firmware version" placeholder="image version" value={fw.version} onChange={(e) => setFw({ ...fw, version: e.target.value })} />
        {btn('flash_firmware', 'Flash firmware', { node, component: fw.component, version: fw.version }, { id: 'flash_firmware', disabled: !node || !fw.version })}
      </div>
      <div style={row}>
        <select className="dc-input" aria-label="Fabric manager operation" value={fm} onChange={(e) => setFm(e.target.value)}>
          {FM_OPS.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
        {btn('fabric_manager', 'Fabric manager', { node, op: fm }, { id: 'fabric_manager', disabled: !node })}
        <select className="dc-input" aria-label="Fan module" value={fan} onChange={(e) => setFan(e.target.value)}>
          {[1, 2, 3, 4, 5, 6].map((i) => <option key={i} value={String(i)}>fan {i}</option>)}
        </select>
        {btn('replace_fan', 'Replace fan', { node, fan: Number(fan) }, { id: 'replace_fan', disabled: !node })}
      </div>
      <div style={row}>
        <select className="dc-input" aria-label="Power limit target" value={pl.gpu} onChange={(e) => setPl({ ...pl, gpu: e.target.value })}>
          <option value="all">all GPUs</option>
          {Array.from({ length: 8 }, (_, i) => <option key={i} value={String(i)}>GPU{i}</option>)}
        </select>
        <input className="dc-input" aria-label="Power limit watts" placeholder="watts" style={{ width: 80 }} value={pl.watts} onChange={(e) => setPl({ ...pl, watts: e.target.value })} />
        {btn('set_power_limit', 'Set power limit', { node, gpu: pl.gpu === 'all' ? 'all' : Number(pl.gpu), watts: Number(pl.watts) }, { id: 'set_power_limit', disabled: !node || !pl.watts })}
        {btn('persist_power_limit', 'Persist to boot policy', { node }, { id: 'persist_power_limit', disabled: !node })}
      </div>

      <div className="dc-drawer-label mt-2">Command output</div>
      <pre data-testid="gpu-output" style={{ ...MONO, whiteSpace: 'pre-wrap', background: '#0c0a09', color: '#e7e5e4', padding: 8, borderRadius: 6, minHeight: 48, maxHeight: 240, overflow: 'auto' }}>
        {output || 'Run a read-only command (XID log, NVLink status, DCGM health ...) to see its output here.'}
      </pre>
    </section>
  )
}
