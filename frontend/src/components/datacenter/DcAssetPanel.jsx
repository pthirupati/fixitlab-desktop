import { useState } from 'react'

/* The datacenter's CMDB and the hands-on work on it: every asset in one searchable list, its cables and ports,
   racking / removing servers and parts, and the change history. The engine decides what is allowed. */

const TABS = [['assets', 'Assets'], ['cables', 'Cables & ports'], ['hardware', 'Install / remove'], ['history', 'Change history']]
const PART_LABELS = { dimm: 'DIMM', disk: 'Drive', pcie: 'PCIe card', nic: 'NIC', gpu: 'GPU', psu: 'Power supply', fan: 'Fan' }
const BTN = 'rounded border border-stone-300 px-2 py-0.5 text-[11px] hover:bg-stone-100 disabled:opacity-40'
const DANGER = 'rounded border border-red-300 text-red-700 px-2 py-0.5 text-[11px] hover:bg-red-50 disabled:opacity-40'
const FIELD = 'rounded border border-stone-300 px-2 py-1 text-xs bg-white'

export default function DcAssetPanel({ cmdb, busy = false, onAction, onOpenServer, onClose, initialAssetId = '' }) {
  const [tab, setTab] = useState('assets')
  const [assetId, setAssetId] = useState(initialAssetId)
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const [rack, setRack] = useState('')
  const [unit, setUnit] = useState('')
  const [hostname, setHostname] = useState('')
  const [port, setPort] = useState('')
  const [cableType, setCableType] = useState('DAC')

  const assets = cmdb?.assets || []
  const racks = cmdb?.racks || []
  const asset = assets.find((a) => a.asset_id === assetId) || assets[0] || null
  const needle = query.trim().toLowerCase()
  const shown = needle
    ? assets.filter((a) => [a.hostname, a.serial, a.asset_tag, a.rack, a.model, a.role].some((v) => String(v || '').toLowerCase().includes(needle)))
    : assets
  const rackId = rack || racks[0]?.id || ''
  const freeUnits = racks.find((r) => r.id === rackId)?.free_units || []

  const act = async (action, payload) => {
    setError('')
    const res = await onAction(action, payload)
    if (res && res.ok === false) setError(res.error || 'The engine refused that action')
    return res
  }

  const picker = (
    <label className="flex items-center gap-2 text-xs">
      Server
      <select className={FIELD} value={asset?.asset_id || ''} onChange={(e) => setAssetId(e.target.value)}>
        {assets.map((a) => <option key={a.asset_id} value={a.asset_id}>{a.hostname} · {a.rack} U{a.u_slot}</option>)}
      </select>
    </label>
  )

  return (
    <div className="fixed inset-x-3 top-16 bottom-3 z-50 mx-auto max-w-5xl flex flex-col rounded-lg shadow-2xl bg-white text-stone-900"
      role="dialog" aria-label="CMDB and hands-on work" data-testid="dc-asset-panel"
      // Typing a hostname here must not walk the 3D hall or jump rooms.
      onKeyDown={(e) => { if (e.key !== 'Escape') e.stopPropagation() }}>
      <div className="flex items-center gap-1 border-b border-stone-200 px-3 py-2">
        <strong className="text-sm mr-3">CMDB</strong>
        {TABS.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={tab === id} onClick={() => { setTab(id); setError('') }}
            className={`rounded px-2 py-1 text-xs ${tab === id ? 'bg-orange-600 text-white' : 'hover:bg-stone-100'}`}>{label}</button>
        ))}
        <button type="button" className={`${BTN} ml-auto`} onClick={onClose} aria-label="Close CMDB">Close</button>
      </div>
      {error && <p role="alert" className="m-0 px-3 py-1.5 text-xs text-red-700 bg-red-50">{error}</p>}
      <div className="flex-1 overflow-auto p-3">
        {!cmdb && <p className="text-xs">The CMDB is loading.</p>}

        {cmdb && tab === 'assets' && (
          <>
            <input className={`${FIELD} mb-2 w-72`} placeholder="Search hostname, serial, rack, model" aria-label="Search assets"
              value={query} onChange={(e) => setQuery(e.target.value)} />
            <table className="w-full text-xs border-collapse">
              <thead><tr className="text-left text-stone-500">{['Hostname', 'Role', 'Rack / U', 'Vendor and model', 'Serial', 'Power', 'Health', ''].map((h) => <th key={h} className="py-1 pr-3">{h}</th>)}</tr></thead>
              <tbody>
                {shown.map((a) => (
                  <tr key={a.asset_id} className="border-t border-stone-100" data-testid={`dc-asset-${a.hostname}`}>
                    <td className="py-1 pr-3 font-semibold">{a.hostname}</td>
                    <td className="pr-3">{a.role || '—'}</td>
                    <td className="pr-3">{a.rack} U{a.u_slot}</td>
                    <td className="pr-3">{a.vendor} {a.model}</td>
                    <td className="pr-3 font-mono">{a.serial}</td>
                    <td className="pr-3">{a.power}</td>
                    <td className={`pr-3 ${a.faults.length ? 'text-red-700' : 'text-emerald-700'}`}>{a.faults.length ? `${a.faults.join(', ')} failed` : 'OK'}</td>
                    <td><button type="button" className={BTN} onClick={() => onOpenServer(a.asset_id)}>Open server</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {cmdb.retired?.length > 0 && <p className="mt-3 text-xs text-stone-500">Retired: {cmdb.retired.map((r) => `${r.hostname} (${r.serial})`).join(', ')}</p>}
          </>
        )}

        {cmdb && tab === 'cables' && asset && (
          <div className="space-y-2">
            {picker}
            {asset.cables.map((c) => (
              <div key={c.id} className="flex items-center gap-3 border-t border-stone-100 pt-1.5 text-xs">
                <span className={`inline-block h-2 w-2 rounded-full ${c.status === 'seated' ? 'bg-emerald-600' : 'bg-red-600'}`} />
                <span className="w-24 font-semibold">{c.port}</span>
                <span className="flex-1">{c.id} · {c.type} · {c.status}</span>
                {c.status === 'seated'
                  ? <button type="button" className={BTN} disabled={busy} onClick={() => act('unplug_cable', { asset_id: asset.asset_id, cable_id: c.id })}>Unplug</button>
                  : <button type="button" className={BTN} disabled={busy} onClick={() => act('plug_cable', { asset_id: asset.asset_id, cable_id: c.id })}>Plug in</button>}
                {!asset.protected && <button type="button" className={DANGER} disabled={busy || c.status === 'seated'} title={c.status === 'seated' ? 'Unplug it first' : 'Pull the cable out'}
                  onClick={() => act('remove_cable', { asset_id: asset.asset_id, cable_id: c.id })}>Remove</button>}
              </div>
            ))}
            {!asset.protected && (
              <div className="flex items-center gap-2 pt-2">
                <input className={`${FIELD} w-32`} placeholder="Port, e.g. eth2" aria-label="Port" value={port} onChange={(e) => setPort(e.target.value)} />
                <select className={FIELD} aria-label="Cable type" value={cableType} onChange={(e) => setCableType(e.target.value)}>
                  {['DAC', 'fiber', 'RJ45'].map((t) => <option key={t}>{t}</option>)}
                </select>
                <button type="button" className={BTN} disabled={busy || !port.trim()}
                  onClick={() => act('add_cable', { asset_id: asset.asset_id, port: port.trim(), cable_type: cableType })}>Patch new cable</button>
              </div>
            )}
          </div>
        )}

        {cmdb && tab === 'hardware' && (
          <div className="space-y-4">
            <fieldset className="border border-stone-200 rounded p-2">
              <legend className="text-xs font-semibold px-1">Rack a new server</legend>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select className={FIELD} aria-label="Rack" value={rackId} onChange={(e) => { setRack(e.target.value); setUnit('') }}>
                  {racks.map((r) => <option key={r.id} value={r.id}>{r.id} ({r.free_units.length} U free)</option>)}
                </select>
                <select className={FIELD} aria-label="Rack unit" value={unit} onChange={(e) => setUnit(e.target.value)}>
                  <option value="">Choose U</option>
                  {freeUnits.map((u) => <option key={u} value={u}>U{u}</option>)}
                </select>
                <input className={FIELD} placeholder="Hostname" aria-label="Hostname" value={hostname} onChange={(e) => setHostname(e.target.value)} />
                <button type="button" className={BTN} disabled={busy || !unit || !hostname.trim()}
                  onClick={async () => {
                    const res = await act('install_server', { rack_id: rackId, u_slot: Number(unit), hostname: hostname.trim() })
                    if (res?.ok !== false) { setHostname(''); setUnit('') }
                  }}>Install server</button>
              </div>
            </fieldset>

            {asset && (
              <fieldset className="border border-stone-200 rounded p-2 space-y-2">
                <legend className="text-xs font-semibold px-1">Parts</legend>
                <div className="flex items-center gap-3">
                  {picker}
                  <span className="text-xs text-stone-500">Power {asset.power}</span>
                  {!asset.protected && <button type="button" className={`${DANGER} ml-auto`} disabled={busy}
                    onClick={() => act('remove_server', { asset_id: asset.asset_id })}>Remove server from rack</button>}
                </div>
                {asset.protected
                  ? <p className="text-xs m-0">This server belongs to the graded ticket. Repair it with the replace actions in its drawer.</p>
                  : Object.entries(PART_LABELS).map(([kind, label]) => (
                    <div key={kind} className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="w-24 text-stone-500">{label}</span>
                      {(asset.parts[kind] || []).map((id) => (
                        <button key={id} type="button" className={BTN} disabled={busy} title={`Remove ${label} ${id}`}
                          onClick={() => act('remove_part', { asset_id: asset.asset_id, part: kind, unit_id: id })}>{id} ×</button>
                      ))}
                      {asset.removed_parts.filter((r) => r.part === kind).map((r) => (
                        <button key={r.id} type="button" className={`${BTN} border-dashed`} disabled={busy}
                          onClick={() => act('install_part', { asset_id: asset.asset_id, part: kind, unit_id: r.id })}>Refit {r.id}</button>
                      ))}
                      {(kind === 'dimm' || kind === 'disk') && (
                        <button type="button" className={BTN} disabled={busy} aria-label={`Add ${label}`}
                          onClick={() => act('install_part', { asset_id: asset.asset_id, part: kind })}>+ add</button>
                      )}
                    </div>
                  ))}
              </fieldset>
            )}
          </div>
        )}

        {cmdb && tab === 'history' && (
          cmdb.changes?.length
            ? cmdb.changes.map((c, i) => <p key={i} className="m-0 py-1 text-xs border-t border-stone-100"><span className="font-mono text-stone-500">{c.time}</span> · <strong>{c.hostname}</strong> · {c.detail} · {c.by}</p>)
            : <p className="text-xs">No hardware changes yet.</p>
        )}
      </div>
    </div>
  )
}
