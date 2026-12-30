import { useState } from 'react'

const ACTION_COLOR = { ALLOW: '#5DB85D', DROP: '#D9534F', REJECT: '#F5A623' }
const PROBE_SERVICES = ['SSH', 'HTTP', 'HTTPS', 'MySQL', 'RDP']

function Chips({ items }) {
  return <span className="flex flex-wrap gap-1">{(items || []).map((i) => <span key={i} className="px-1.5 rounded bg-[#22303f] text-[10px]">{i}</span>)}</span>
}

function Pick({ label, options, value, onChange, testId }) {
  const toggle = (o) => onChange(value.includes(o) ? value.filter((v) => v !== o) : [...value, o])
  return (
    <fieldset className="text-xs" data-testid={testId}>
      <legend className="text-[10px] uppercase text-[#8FA5B8] mb-1">{label}</legend>
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {options.map((o) => (
          <label key={o} className="flex items-center gap-1">
            <input type="checkbox" checked={value.includes(o)} onChange={() => toggle(o)} aria-label={`${label}: ${o}`} /> {o}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

/** Distributed firewall policy: ordered rules over security groups, a default rule, and Traceflow to prove a flow. */
export default function NsxMicroSegmentationPanel({ nsx, vms = [], onAction, acting }) {
  const [name, setName] = useState('')
  const [sources, setSources] = useState([])
  const [dests, setDests] = useState([])
  const [services, setServices] = useState([])
  const [action, setAction] = useState('ALLOW')
  const [appliedTo, setAppliedTo] = useState('DFW')
  const [position, setPosition] = useState('')
  const [traceSrc, setTraceSrc] = useState('')
  const [traceDst, setTraceDst] = useState('')
  const [traceSvc, setTraceSvc] = useState('MySQL')

  const enabled = nsx?.enabled
  const rules = nsx?.firewall_rules || []
  const groups = nsx?.groups || []
  const vmNames = vms.map((v) => v.name).filter((n) => /-prod-/.test(n))
  const trace = nsx?.last_trace

  if (enabled && !nsx?.groups) return <LegacyNsx nsx={nsx} onAction={onAction} acting={acting} />

  const targets = ['any', ...groups.map((g) => g.name)]
  const lastIdx = Math.max(rules.length - 1, 0)
  const pos = position === '' ? lastIdx : Number(position)

  const add = async () => {
    await onAction('nsx_rule_add', { name, sources, destinations: dests, services, action, applied_to: appliedTo, position: pos })
  }

  return (
    <div className="space-y-3" data-testid="nsx-panel">
      <div className="vm-panel p-4 flex items-center gap-3">
        <span className={`w-11 h-11 rounded-[11px] flex items-center justify-center text-lg ${enabled ? 'bg-[rgba(93,184,93,.12)] text-[#5DB85D]' : 'bg-[rgba(245,166,35,.12)] text-[#F5A623]'}`}>
          {enabled ? '✓' : '!'}
        </span>
        <div className="flex-1">
          <p className="text-sm font-bold text-white m-0">NSX {nsx?.manager || 'Manager'}</p>
          <p className="text-xs text-[#8FA5B8] m-0 mt-1">
            {enabled ? `Distributed firewall ${nsx?.dfw_enabled === false ? 'DISABLED — every flow is allowed' : 'enabled'} · v${nsx?.version || '—'}` : 'NSX is not connected — enable it to configure the distributed firewall'}
          </p>
        </div>
        {!enabled && <button type="button" disabled={acting} onClick={() => onAction('enable_nsx')} className="vm-btn vm-btn-blue text-xs py-2 px-4">Connect NSX</button>}
        {enabled && (
          <label className="text-xs flex items-center gap-2">
            <input type="checkbox" checked={nsx?.dfw_enabled !== false} disabled={acting}
              onChange={(e) => onAction('nsx_dfw_toggle', { enabled: e.target.checked })} aria-label="Distributed firewall enabled" /> DFW enabled
          </label>
        )}
      </div>

      {enabled && (
        <>
          <div className="vm-panel">
            <div className="vm-panel-header">Security groups</div>
            <div className="vm-panel-body">
              <table className="vm-table">
                <thead><tr><th>Group</th><th>Members (VMs)</th></tr></thead>
                <tbody>{groups.map((g) => <tr key={g.id}><td>{g.name}</td><td><Chips items={g.members} /></td></tr>)}</tbody>
              </table>
            </div>
          </div>

          <div className="vm-panel">
            <div className="vm-panel-header">Distributed firewall rules (evaluated top to bottom)</div>
            <div className="vm-panel-body overflow-x-auto">
              <table className="vm-table">
                <thead><tr><th>#</th><th>Name</th><th>Sources</th><th>Destinations</th><th>Services</th><th>Applied to</th><th>Action</th><th>On</th><th /></tr></thead>
                <tbody>
                  {rules.map((r, i) => (
                    <tr key={r.id} data-testid={`nsx-rule-${r.id}`} style={r.enabled === false ? { opacity: 0.5 } : undefined}>
                      <td>{i + 1}</td>
                      <td>{r.name}{r.default && <span className="ml-1 text-[10px] text-[#8FA5B8]">(default)</span>}</td>
                      <td><Chips items={r.sources} /></td>
                      <td><Chips items={r.destinations} /></td>
                      <td><Chips items={r.services} /></td>
                      <td>{r.applied_to}</td>
                      <td>
                        {r.default ? (
                          <select value={r.action} disabled={acting} className="vm-input !pl-2 text-xs" aria-label="Default rule action"
                            onChange={(e) => onAction('nsx_rule_edit', { rule_id: r.id, action: e.target.value })}>
                            {Object.keys(ACTION_COLOR).map((a) => <option key={a}>{a}</option>)}
                          </select>
                        ) : <span style={{ color: ACTION_COLOR[r.action] }}>{r.action}</span>}
                      </td>
                      <td>{!r.default && <input type="checkbox" checked={r.enabled !== false} disabled={acting} aria-label={`Enable ${r.name}`}
                        onChange={(e) => onAction('nsx_rule_edit', { rule_id: r.id, enabled: e.target.checked })} />}</td>
                      <td className="whitespace-nowrap">
                        {!r.default && (
                          <>
                            <button type="button" className="vm-btn text-[10px] py-0.5 px-1.5" disabled={acting || i === 0} aria-label={`Move ${r.name} up`}
                              onClick={() => onAction('nsx_rule_move', { rule_id: r.id, position: i - 1 })}>↑</button>
                            <button type="button" className="vm-btn text-[10px] py-0.5 px-1.5 ml-1" disabled={acting || i >= rules.length - 2} aria-label={`Move ${r.name} down`}
                              onClick={() => onAction('nsx_rule_move', { rule_id: r.id, position: i + 1 })}>↓</button>
                            <button type="button" className="vm-btn vm-btn-red text-[10px] py-0.5 px-1.5 ml-1" disabled={acting} aria-label={`Delete ${r.name}`}
                              onClick={() => onAction('nsx_rule_delete', { rule_id: r.id })}>Delete</button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className="mt-4 space-y-3 border-t border-[#22303f] pt-3">
                <p className="text-[11px] uppercase text-[#8FA5B8] m-0">Add rule</p>
                <div className="grid grid-cols-2 gap-2">
                  <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Rule name" aria-label="Rule name" className="vm-input !pl-2 text-xs" />
                  <select value={action} onChange={(e) => setAction(e.target.value)} aria-label="Rule action" className="vm-input !pl-2 text-xs">
                    {Object.keys(ACTION_COLOR).map((a) => <option key={a}>{a}</option>)}
                  </select>
                </div>
                <Pick label="Sources" options={targets} value={sources} onChange={setSources} testId="nsx-sources" />
                <Pick label="Destinations" options={targets} value={dests} onChange={setDests} testId="nsx-dests" />
                <Pick label="Services" options={nsx?.services || []} value={services} onChange={setServices} testId="nsx-services" />
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <label>Applied to
                    <select value={appliedTo} onChange={(e) => setAppliedTo(e.target.value)} className="vm-input !pl-2 text-xs w-full">
                      <option>DFW</option>{groups.map((g) => <option key={g.id}>{g.name}</option>)}
                    </select>
                  </label>
                  <label>Insert before
                    <select value={position === '' ? String(lastIdx) : position} onChange={(e) => setPosition(e.target.value)} className="vm-input !pl-2 text-xs w-full" aria-label="Insert before rule">
                      {rules.map((r, i) => <option key={r.id} value={i}>{i + 1}. {r.name}</option>)}
                    </select>
                  </label>
                </div>
                <button type="button" disabled={acting || !name.trim()} onClick={add} className="vm-btn vm-btn-green text-xs">Publish rule</button>
              </div>
            </div>
          </div>

          <div className="vm-panel">
            <div className="vm-panel-header">Traceflow</div>
            <div className="vm-panel-body space-y-2">
              <div className="grid grid-cols-3 gap-2">
                <select value={traceSrc} onChange={(e) => setTraceSrc(e.target.value)} aria-label="Traceflow source" className="vm-input !pl-2 text-xs">
                  <option value="">Source VM…</option>{vmNames.map((n) => <option key={n}>{n}</option>)}
                </select>
                <select value={traceDst} onChange={(e) => setTraceDst(e.target.value)} aria-label="Traceflow destination" className="vm-input !pl-2 text-xs">
                  <option value="">Destination VM…</option>{vmNames.map((n) => <option key={n}>{n}</option>)}
                </select>
                <select value={traceSvc} onChange={(e) => setTraceSvc(e.target.value)} aria-label="Traceflow service" className="vm-input !pl-2 text-xs">
                  {PROBE_SERVICES.map((s) => <option key={s}>{s}</option>)}
                </select>
              </div>
              <button type="button" className="vm-btn vm-btn-blue text-xs" disabled={acting || !traceSrc || !traceDst}
                onClick={() => onAction('nsx_traceflow', { source: traceSrc, destination: traceDst, service: traceSvc })}>Trace</button>
              {trace && (
                <p className="text-xs m-0" data-testid="nsx-trace">
                  Last trace: {trace.source} → {trace.destination} {trace.service}:{' '}
                  <strong style={{ color: ACTION_COLOR[trace.verdict] }}>{trace.verdict}</strong> by “{trace.rule}”
                </p>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  )
}

/** The original panel, kept as it was for sessions that are not built on the firewall model above. */
function LegacyNsx({ nsx, onAction, acting }) {
  const [ruleName, setRuleName] = useState('Allow-App-Tier')
  const [source, setSource] = useState('10.20.30.0/24')
  const [dest, setDest] = useState('10.20.40.0/24')
  const [service, setService] = useState('HTTPS')
  const rules = nsx?.firewall_rules || []
  const segments = nsx?.segments || []
  return (
    <div className="space-y-3" data-testid="nsx-panel-legacy">
      <div className="vm-panel">
        <div className="vm-panel-header">Transport Segments</div>
        <div className="vm-panel-body">
          <table className="vm-table">
            <thead><tr><th>Name</th><th>VLAN</th><th>Subnets</th></tr></thead>
            <tbody>
              {segments.map(s => (
                <tr key={s.id}><td>{s.name}</td><td>{s.vlan}</td><td>{(s.subnets || []).join(', ')}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="vm-panel">
        <div className="vm-panel-header">Distributed Firewall Rules</div>
        <div className="vm-panel-body space-y-3">
          {nsx?.microseg_missing && (
            <p className="text-xs text-[#F5A623]">Required micro-segmentation rule missing for prod tier.</p>
          )}
          <table className="vm-table">
            <thead><tr><th>Name</th><th>Action</th><th>Source</th><th>Dest</th><th>Service</th></tr></thead>
            <tbody>
              {rules.map(r => (
                <tr key={r.id}><td>{r.name}</td><td>{r.action}</td><td>{r.source}</td><td>{r.dest}</td><td>{r.service}</td></tr>
              ))}
            </tbody>
          </table>
          <div className="grid grid-cols-2 gap-2">
            <input aria-label="Rule name" value={ruleName} onChange={e => setRuleName(e.target.value)} placeholder="Rule name" className="vm-input !pl-2 text-xs" />
            <select aria-label="Service" value={service} onChange={e => setService(e.target.value)} className="vm-input !pl-2 text-xs">
              {['ANY', 'SSH', 'HTTPS', 'HTTP', 'RDP'].map(s => <option key={s}>{s}</option>)}
            </select>
            <input aria-label="Source" value={source} onChange={e => setSource(e.target.value)} placeholder="Source" className="vm-input !pl-2 text-xs" />
            <input aria-label="Destination" value={dest} onChange={e => setDest(e.target.value)} placeholder="Destination" className="vm-input !pl-2 text-xs" />
          </div>
          <button
            type="button"
            disabled={acting || !ruleName.trim()}
            onClick={() => onAction('create_nsx_firewall_rule', { name: ruleName, source, dest, service, action: 'ALLOW' })}
            className="vm-btn vm-btn-green text-xs"
          >
            Add DFW Rule
          </button>
        </div>
      </div>
    </div>
  )
}
