import { useEffect, useState } from 'react'

/* Cluster Configure — vSphere Availability (HA), VM Overrides and vSphere DRS.
   Every control sends a real engine operation; the backend validates and decides the outcome. */

const POLICIES = [
  ['host_failures', 'Cluster resource percentage: host failures to tolerate'],
  ['percent', 'Percentage of cluster resources reserved as failover capacity'],
  ['disabled', 'Do nothing (admission control disabled)'],
]
const PRIORITIES = [
  ['clusterDefault', 'Cluster default'], ['disabled', 'Disabled'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High'],
]
const AUTOMATION = [
  ['manual', 'Manual'], ['partiallyAutomated', 'Partially automated'], ['fullyAutomated', 'Fully automated'],
]
const gb = (mb) => `${Math.round((mb || 0) / 1024)} GB`

function Section({ title, children, testId }) {
  return (
    <div className="vm-panel" data-testid={testId}>
      <div className="vm-panel-header">{title}</div>
      <div className="vm-panel-body space-y-2">{children}</div>
    </div>
  )
}

function Bar({ pct, color }) {
  return (
    <div className="h-1.5 rounded bg-[#22303f] overflow-hidden">
      <div className="h-full rounded" style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }} />
    </div>
  )
}

export default function VmwareClusterConfigurePanel({ inv, hosts = [], vms = [], datastores = [], onAction, acting }) {
  // runAction rejects on a refused operation (the console already toasts the reason); never leave it unhandled.
  const run = (action, payload) => Promise.resolve(onAction(action, payload)).catch(() => {})
  const ha = inv.ha
  const drs = inv.drs
  const cap = inv.ha_capacity
  const recs = inv.drs_recommendations || []

  const [haOn, setHaOn] = useState(!!ha?.enabled)
  const [monitoring, setMonitoring] = useState(!!ha?.host_monitoring)
  const [policy, setPolicy] = useState(ha?.policy || 'host_failures')
  const [failures, setFailures] = useState(ha?.host_failures ?? 1)
  const [percent, setPercent] = useState(ha?.percent ?? 25)
  const [hb, setHb] = useState(ha?.hb_datastores || [])
  const [drsOn, setDrsOn] = useState(!!drs?.enabled)
  const [automation, setAutomation] = useState(drs?.automation || 'fullyAutomated')
  const [threshold, setThreshold] = useState(drs?.threshold ?? 3)

  useEffect(() => {
    if (!ha) return
    setHaOn(!!ha.enabled); setMonitoring(!!ha.host_monitoring); setPolicy(ha.policy)
    setFailures(ha.host_failures); setPercent(ha.percent); setHb(ha.hb_datastores || [])
  }, [ha?.enabled, ha?.host_monitoring, ha?.policy, ha?.host_failures, ha?.percent, (ha?.hb_datastores || []).join(',')]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!drs) return
    setDrsOn(!!drs.enabled); setAutomation(drs.automation); setThreshold(drs.threshold)
  }, [drs?.enabled, drs?.automation, drs?.threshold]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!ha || !drs) {
    return (
      <div className="vm-panel"><div className="vm-panel-body text-xs text-[#8fa5b8]">
        Cluster-01: vSphere HA {inv.cluster_ha ? 'enabled' : 'disabled'}, DRS {inv.cluster_drs ? 'enabled' : 'disabled'}.
      </div></div>
    )
  }

  const shared = datastores.filter((d) => (d.hosts || []).length >= 2)
  const toggleHb = (id) => setHb((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  const usedPct = cap?.allowable_mb ? (cap.used_mb / cap.allowable_mb) * 100 : 0

  const saveHa = () => run('set_ha_config', {
    enabled: haOn, host_monitoring: monitoring, policy,
    ...(policy === 'host_failures' ? { host_failures: Number(failures) } : {}),
    ...(policy === 'percent' ? { percent: Number(percent) } : {}),
    hb_datastores: hb,
  })
  const saveDrs = () => run('set_drs_config', { enabled: drsOn, automation, threshold: Number(threshold) })

  return (
    <div className="space-y-3" data-testid="cluster-configure">
      <Section title="vSphere Availability (HA)" testId="cluster-ha">
        <label className="flex items-center gap-2 text-xs text-[#e8edf2]">
          <input type="checkbox" checked={haOn} onChange={(e) => setHaOn(e.target.checked)} /> Turn ON vSphere HA
        </label>
        <label className="flex items-center gap-2 text-xs text-[#e8edf2]">
          <input type="checkbox" checked={monitoring} onChange={(e) => setMonitoring(e.target.checked)} /> Enable host monitoring
        </label>
        <label className="block text-xs text-[#8fa5b8]">Admission control policy
          <select className="vm-input mt-1 w-full" value={policy} onChange={(e) => setPolicy(e.target.value)} aria-label="Admission control policy">
            {POLICIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
        {policy === 'host_failures' && (
          <label className="block text-xs text-[#8fa5b8]">Host failures cluster tolerates
            <input type="number" min={1} className="vm-input mt-1 w-24" value={failures} onChange={(e) => setFailures(e.target.value)} aria-label="Host failures to tolerate" />
          </label>
        )}
        {policy === 'percent' && (
          <label className="block text-xs text-[#8fa5b8]">Failover capacity (%)
            <input type="number" min={1} max={99} className="vm-input mt-1 w-24" value={percent} onChange={(e) => setPercent(e.target.value)} aria-label="Failover capacity percentage" />
          </label>
        )}
        <div>
          <p className="text-[11px] font-semibold text-[#e8edf2] m-0 mb-1">Heartbeat datastores (datastores both hosts can see)</p>
          <div className="flex flex-wrap gap-3">
            {shared.map((d) => (
              <label key={d.id} className="flex items-center gap-1 text-xs text-[#e8edf2]">
                <input type="checkbox" checked={hb.includes(d.id)} onChange={() => toggleHb(d.id)} aria-label={`Heartbeat ${d.name}`} /> {d.name}
              </label>
            ))}
          </div>
        </div>
        <button type="button" disabled={acting} onClick={saveHa} className="vm-btn vm-btn-blue text-[11px]">Apply vSphere HA settings</button>
        {cap && (
          <div data-testid="ha-capacity" className="pt-2 border-t border-[#22303f]">
            <p className="text-[11px] text-[#8fa5b8] m-0 mb-1">
              Memory reservations: {gb(cap.used_mb)} of {gb(cap.allowable_mb)} allowed
              ({gb(cap.reserve_mb)} of {gb(cap.total_mb)} kept as failover reserve)
            </p>
            <Bar pct={usedPct} color={cap.ok ? '#5DB85D' : '#D9534F'} />
            {!cap.ok && <p className="text-[11px] text-[#D9534F] m-0 mt-1">Configured failover level is not satisfied.</p>}
          </div>
        )}
      </Section>

      <Section title="VM Overrides (restart priority)" testId="cluster-overrides">
        <table className="vm-table">
          <thead><tr>{['Virtual machine', 'Host', 'Power', 'HA restart priority'].map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>
            {vms.map((v) => (
              <tr key={v.id}>
                <td>{v.name}</td>
                <td>{hosts.find((h) => h.id === v.host_id)?.name || v.host_id}</td>
                <td>{v.power}</td>
                <td>
                  <select className="vm-input" value={v.ha_restart_priority || 'clusterDefault'} disabled={acting}
                    aria-label={`Restart priority for ${v.name}`}
                    onChange={(e) => run('set_vm_ha_override', { vm_id: v.id, restart_priority: e.target.value })}>
                    {PRIORITIES.map(([val, l]) => <option key={val} value={val}>{l}</option>)}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section title="vSphere DRS" testId="cluster-drs">
        <label className="flex items-center gap-2 text-xs text-[#e8edf2]">
          <input type="checkbox" checked={drsOn} onChange={(e) => setDrsOn(e.target.checked)} /> Turn ON vSphere DRS
        </label>
        <label className="block text-xs text-[#8fa5b8]">Automation level
          <select className="vm-input mt-1 w-full" value={automation} onChange={(e) => setAutomation(e.target.value)} aria-label="DRS automation level">
            {AUTOMATION.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
        <label className="block text-xs text-[#8fa5b8]">Migration threshold (1 conservative – 5 aggressive)
          <input type="number" min={1} max={5} className="vm-input mt-1 w-24" value={threshold} onChange={(e) => setThreshold(e.target.value)} aria-label="DRS migration threshold" />
        </label>
        <div className="flex gap-2">
          <button type="button" disabled={acting} onClick={saveDrs} className="vm-btn vm-btn-blue text-[11px]">Apply vSphere DRS settings</button>
          <button type="button" disabled={acting || !drs.enabled} onClick={() => run('run_drs')} className="vm-btn text-[11px]">Run DRS now</button>
        </div>
        <div className="pt-2 border-t border-[#22303f]">
          <p className="text-[11px] font-semibold text-[#e8edf2] m-0 mb-1">Host CPU load</p>
          {hosts.map((h) => (
            <div key={h.id} className="mb-1">
              <div className="flex justify-between text-[11px] text-[#8fa5b8]"><span>{h.name}</span><span>{h.cpu_pct}%</span></div>
              <Bar pct={h.cpu_pct} color={h.cpu_pct > 60 ? '#F5A623' : '#2D7CFF'} />
            </div>
          ))}
          <p className="text-[11px] text-[#8fa5b8] m-0 mt-1" data-testid="drs-imbalance">Difference between the busiest and idlest host: {inv.drs_imbalance ?? 0} points</p>
        </div>
        <div data-testid="drs-recommendations">
          <p className="text-[11px] font-semibold text-[#e8edf2] m-0 mb-1">DRS recommendations</p>
          {recs.length === 0 ? (
            <p className="text-[11px] text-[#8fa5b8] m-0">{drs.enabled ? 'None — the cluster is balanced.' : 'DRS is off, so no recommendations are generated.'}</p>
          ) : (
            <table className="vm-table">
              <thead><tr>{['Virtual machine', 'From', 'To', 'Reason', ''].map((h) => <th key={h}>{h}</th>)}</tr></thead>
              <tbody>
                {recs.map((r) => (
                  <tr key={r.vm_id}>
                    <td>{r.vm_name}</td><td>{r.from_name}</td><td>{r.to_name}</td><td>{r.reason}</td>
                    <td><button type="button" disabled={acting} className="vm-btn vm-btn-blue text-[10px]"
                      onClick={() => run('apply_drs_recommendation', { vm_id: r.vm_id })}>Apply</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </Section>
    </div>
  )
}
