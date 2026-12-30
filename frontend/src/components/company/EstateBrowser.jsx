import { useMemo, useState } from 'react'
import CiDetail from './CiDetail'
import { kindLabel, locationText, matches, rooms } from './estate'
import { useCompany } from './useCompany'

const MAX_RESULTS = 100
const KIND_COLOUR = {
  server: 'bg-sky-900/60', hypervisor: 'bg-indigo-900/60', gpu_server: 'bg-emerald-900/60', storage: 'bg-amber-900/60',
  backup: 'bg-orange-900/60', tape: 'bg-orange-900/60', switch: 'bg-slate-700/70', router: 'bg-slate-700/70',
  firewall: 'bg-red-900/60', load_balancer: 'bg-fuchsia-900/60', pdu: 'bg-yellow-900/50',
}

/** The physical estate: sites, rooms, rows, racks and U positions, from the same records as the CMDB. */
export default function EstateBrowser({ initialId = '', links = true }) {
  const { data, error, load } = useCompany()
  const [selected, setSelected] = useState(initialId)
  const [site, setSite] = useState('')
  const [room, setRoom] = useState('')
  const [kind, setKind] = useState('')
  const [text, setText] = useState('')

  const items = data?.items
  const byId = useMemo(() => Object.fromEntries((items || []).map((ci) => [ci.id, ci])), [items])
  const physical = useMemo(() => (items || []).filter((ci) => ci.location), [items])

  if (error) return <div className="glass-card p-8 text-center text-sm text-accent-red">{error}</div>
  if (!data) return <div className="glass-card p-8 text-center text-sm text-surface-400">Loading datacenter…</div>

  const ci = byId[selected]
  const currentSite = site || ci?.site || data.company.sites[0].id
  const siteRooms = rooms(physical, currentSite)
  const roomNames = Object.keys(siteRooms).sort()
  const currentRoom = siteRooms[room] ? room : (ci?.location && siteRooms[ci.location.room] ? ci.location.room : roomNames[0])
  const racks = Object.entries(siteRooms[currentRoom] || {}).sort(([a], [b]) => a.localeCompare(b))
  const searching = Boolean(text.trim() || kind)
  const found = searching ? physical.filter((item) => (!kind || item.kind === kind) && matches(item, text)) : []
  const kinds = [...new Set(physical.map((item) => item.kind))].sort()
  const count = (wanted) => physical.filter((item) => wanted.includes(item.kind)).length

  const open = (id) => {
    setSelected(id)
    const target = byId[id]
    if (target?.location) { setSite(target.site); setRoom(target.location.room) }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <input
          type="search" aria-label="Search the datacenter" value={text} onChange={(e) => setText(e.target.value)}
          placeholder="Search name, IP, serial, model, rack…" className="input-field text-sm py-1 w-72"
        />
        <select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)} className="input-field text-sm py-1 w-44">
          <option value="">All types</option>
          {kinds.map((k) => <option key={k} value={k}>{kindLabel(k)}</option>)}
        </select>
        <button type="button" onClick={load} className="btn-secondary text-sm">Refresh</button>
        <span className="text-surface-500">
          {count(['server', 'hypervisor', 'gpu_server'])} servers ({count(['gpu_server'])} GPU) · {count(['storage', 'backup', 'tape'])} storage and backup ·{' '}
          {count(['switch', 'router', 'firewall', 'load_balancer'])} network · {count(['pdu'])} PDUs
        </span>
      </div>

      {ci && <CiDetail ci={ci} byId={byId} items={data.items} onSelect={open} links={links} />}

      {searching ? (
        <div className="glass-card p-4 text-sm space-y-1">
          <p className="text-surface-500">
            {found.length} found{found.length > MAX_RESULTS ? `, showing the first ${MAX_RESULTS}` : ''}
          </p>
          {found.slice(0, MAX_RESULTS).map((item) => (
            <p key={item.id}>
              <button type="button" onClick={() => open(item.id)} className="text-accent-cyan hover:underline mr-3">{item.name}</button>
              <span className="text-surface-400">{kindLabel(item.kind)} · {locationText(item)} · {item.ip || item.mgmt_ip}</span>
            </p>
          ))}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Sites">
            {data.company.sites.map((s) => (
              <button key={s.id} type="button" aria-pressed={s.id === currentSite} onClick={() => { setSite(s.id); setRoom(''); setSelected('') }}
                className={`px-3 py-1 rounded-full text-xs border ${s.id === currentSite ? 'border-accent-cyan text-accent-cyan' : 'border-surface-700 text-surface-400'}`}>
                {s.name}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Rooms">
            {roomNames.map((name) => (
              <button key={name} type="button" aria-pressed={name === currentRoom} onClick={() => { setRoom(name); setSelected('') }}
                className={`px-3 py-1 rounded text-xs border ${name === currentRoom ? 'border-accent-cyan text-accent-cyan' : 'border-surface-700 text-surface-400'}`}>
                {name} ({Object.keys(siteRooms[name]).length} racks)
              </button>
            ))}
          </div>
          <div className="flex gap-3 overflow-x-auto pb-2">
            {racks.map(([rack, list]) => (
              <section key={rack} aria-label={`Rack ${rack}`} className="glass-card p-2 w-52 shrink-0 text-xs">
                <h3 className="font-semibold text-surface-100 mb-1">{rack} <span className="text-surface-500 font-normal">row {list[0].location.row}</span></h3>
                {list.map((item) => (
                  <button key={item.id} type="button" onClick={() => setSelected(item.id)} title={`${item.name} · ${item.model}`}
                    style={{ minHeight: `${Math.max(1, item.location.height) * 0.6 + 0.6}rem` }}
                    className={`flex w-full items-center gap-1 text-left px-1 mb-px rounded border ${item.id === selected ? 'border-accent-cyan' : 'border-transparent'} ${KIND_COLOUR[item.kind] || 'bg-surface-800'}`}>
                    <span className="font-mono text-surface-500 w-7 shrink-0">{item.location.u ? `U${item.location.u}` : '0U'}</span>
                    <span className={`truncate ${item.status === 'up' ? 'text-surface-100' : 'text-accent-red'}`}>{item.name}</span>
                  </button>
                ))}
              </section>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
