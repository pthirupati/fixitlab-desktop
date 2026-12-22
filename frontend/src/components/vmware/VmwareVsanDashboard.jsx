import { useState } from 'react'

/** Disk Management: claim devices into disk groups (one flash cache device plus capacity devices per group). */
function DiskManagement({ vsan, onAction, acting }) {
  const [sel, setSel] = useState({}) // host -> { cache: id, caps: { id: true } }
  const unclaimed = vsan.unclaimed_disks || []
  const groups = vsan.disk_groups || []
  const hosts = [...new Set([...groups.map(g => g.host), ...unclaimed.map(d => d.host)])]
  const pick = (host) => sel[host] || { cache: '', caps: {} }
  const setCache = (host, id) => setSel(s => ({ ...s, [host]: { ...pick(host), cache: id, caps: { ...pick(host).caps, [id]: false } } }))
  const toggleCap = (host, id) => setSel(s => ({ ...s, [host]: { ...pick(host), caps: { ...pick(host).caps, [id]: !pick(host).caps[id] } } }))
  const health = vsan.health === 'healthy' ? '#5DB85D' : '#F5A623'

  return (
    <div className="vm-panel" data-testid="vsan-disk-management">
      <div className="vm-panel-header flex items-center justify-between">
        <span>vSAN disk management</span>
        <span className="text-[10px] font-bold px-2 py-0.5 rounded" style={{ background: `${health}22`, color: health }}>{vsan.health}</span>
      </div>
      <div className="vm-panel-body space-y-4">
        <div className="grid grid-cols-3 gap-3 text-center text-xs">
          <div className="rounded-lg border border-[#2d3a4a] p-3 bg-[#16222f]"><p className="text-[10px] text-[#8fa5b8] m-0">Cluster status</p><p className="font-bold text-white m-0 mt-1">{vsan.cluster_status}</p></div>
          <div className="rounded-lg border border-[#2d3a4a] p-3 bg-[#16222f]"><p className="text-[10px] text-[#8fa5b8] m-0">Raw capacity</p><p className="font-bold text-white m-0 mt-1" data-testid="vsan-raw">{vsan.capacity_raw_tb ?? 0} TB</p></div>
          <div className="rounded-lg border border-[#2d3a4a] p-3 bg-[#16222f]"><p className="text-[10px] text-[#8fa5b8] m-0">Required</p><p className="font-bold text-white m-0 mt-1">{vsan.min_raw_tb} TB</p></div>
        </div>
        {vsan.policy && <p className="text-[10px] text-[#8fa5b8] m-0">{vsan.policy}</p>}
        {hosts.map(host => {
          const hostGroups = groups.filter(g => g.host === host)
          const free = unclaimed.filter(d => d.host === host)
          const cur = pick(host)
          return (
            <div key={host} className="border border-[#2d3a4a] rounded p-2 text-xs space-y-2" data-testid={`vsan-host-${host}`}>
              <p className="text-[#5b9bf5] font-semibold m-0">{host}</p>
              {hostGroups.map((g, gi) => (
                <div key={gi} className="text-[#8fa5b8]">
                  <p className="m-0 mb-1 text-white">Disk group {gi + 1}</p>
                  {g.disks.map(d => <div key={d.id} className="flex justify-between py-0.5"><span className="font-mono">{d.id}</span><span>{d.tier} · {d.type} · {d.size_tb} TB</span></div>)}
                </div>
              ))}
              {free.length > 0 && (
                <table className="vm-table">
                  <thead><tr>{['Disk', 'Type', 'Size', 'State', hostGroups.length ? 'Action' : 'Cache', hostGroups.length ? '' : 'Capacity'].map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
                  <tbody>
                    {free.map(d => {
                      const blocked = d.state === 'ineligible'
                      return (
                        <tr key={d.id}>
                          <td className="font-mono text-[10px]">{d.id}</td>
                          <td>{d.type === 'ssd' ? 'Flash' : 'Magnetic'}</td>
                          <td>{d.size_tb} TB</td>
                          <td className={blocked ? 'text-[#D9534F]' : ''}>{blocked ? `Ineligible — ${d.reason}` : 'Eligible'}</td>
                          {hostGroups.length ? (
                            <>
                              <td>
                                <button type="button" disabled={acting || blocked} className="vm-btn text-[10px] py-0.5 px-2"
                                  onClick={() => onAction('vsan_add_capacity_disk', { host_name: host, disk_id: d.id })}>Add to disk group</button>
                              </td>
                              <td />
                            </>
                          ) : (
                            <>
                              <td><input type="radio" name={`cache-${host}`} aria-label={`Cache ${d.id}`} disabled={blocked} checked={cur.cache === d.id} onChange={() => setCache(host, d.id)} /></td>
                              <td><input type="checkbox" aria-label={`Capacity ${d.id}`} disabled={blocked || cur.cache === d.id} checked={!!cur.caps[d.id]} onChange={() => toggleCap(host, d.id)} /></td>
                            </>
                          )}
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
              {free.length > 0 && !hostGroups.length && (
                <button type="button" disabled={acting} className="vm-btn vm-btn-blue text-[11px]"
                  onClick={() => onAction('vsan_create_disk_group', { host_name: host, cache_disk: cur.cache, capacity_disks: Object.keys(cur.caps).filter(k => cur.caps[k]) })}>
                  Create disk group
                </button>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default function VmwareVsanDashboard({ vsan, clusterVsan, onAction, acting }) {
  const v = vsan || {}
  if (v.mode === 'disk_groups') return <DiskManagement vsan={v} onAction={onAction} acting={acting} />
  const healthColor = v.health === 'healthy' ? '#5DB85D' : v.health === 'warning' ? '#F5A623' : '#D9534F'

  return (
    <div className="vm-panel">
      <div className="vm-panel-header flex items-center justify-between">
        <span>vSAN health</span>
        <span className="text-[10px] font-bold px-2 py-0.5 rounded" style={{ background: `${healthColor}22`, color: healthColor }}>
          {v.health || 'unknown'}
        </span>
      </div>
      <div className="vm-panel-body space-y-4">
        <div className="grid grid-cols-3 gap-3 text-center">
          {[
            { label: 'Cluster status', value: v.cluster_status || (clusterVsan ? 'online' : 'off') },
            { label: 'Resync', value: `${v.resync_percent ?? 100}%` },
            { label: 'Components', value: v.components_healthy !== false ? 'Healthy' : 'Degraded' },
          ].map(({ label, value }) => (
            <div key={label} className="rounded-lg border border-[#2d3a4a] p-3 bg-[#16222f]">
              <p className="text-[10px] text-[#8fa5b8] m-0">{label}</p>
              <p className="text-sm font-bold text-white m-0 mt-1">{value}</p>
            </div>
          ))}
        </div>

        {(v.unclaimed_disks || []).length > 0 && (
          <div>
            <p className="text-[11px] font-semibold text-[#F5A623] mb-2">Unclaimed disks ({v.unclaimed_disks.length})</p>
            <table className="vm-table">
              <thead><tr>{['Disk ID', 'Host', 'Size', 'Action'].map(h => <th key={h}>{h}</th>)}</tr></thead>
              <tbody>
                {v.unclaimed_disks.map(d => (
                  <tr key={d.id}>
                    <td className="font-mono text-[10px]">{d.id}</td>
                    <td>{d.host}</td>
                    <td>{d.size_tb} TB</td>
                    <td>
                      <button type="button" disabled={acting} onClick={() => onAction('claim_vsan_disk', { disk_id: d.id })} className="vm-btn vm-btn-blue text-[10px] py-0.5 px-2">
                        Claim
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {(v.disk_groups || []).length > 0 && (
          <div>
            <p className="text-[11px] font-semibold text-white mb-2">Disk groups</p>
            {v.disk_groups.map((dg, i) => (
              <div key={i} className="border border-[#2d3a4a] rounded p-2 mb-2 text-xs">
                <p className="text-[#5b9bf5] font-semibold m-0 mb-1">{dg.host}</p>
                {(dg.disks || []).map(d => (
                  <div key={d.id} className="flex justify-between text-[#8fa5b8] py-0.5">
                    <span className="font-mono">{d.id}</span>
                    <span>{d.tier} · {d.status}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
