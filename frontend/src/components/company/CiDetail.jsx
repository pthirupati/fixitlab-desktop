import { Link } from 'react-router-dom'
import { kindLabel, locationText } from './estate'

const FIELDS = [
  ['role', 'Role'], ['owner', 'Owner team'], ['environment', 'Environment'], ['lifecycle', 'Lifecycle'],
  ['vendor', 'Vendor'], ['model', 'Model'], ['serial', 'Serial'], ['asset_tag', 'Asset tag'], ['os', 'Operating system'],
  ['cores', 'CPU threads'], ['memory_gb', 'Memory (GB)'], ['fqdn', 'FQDN'], ['ip', 'IP address'],
  ['mgmt_ip', 'Management / BMC'], ['region', 'Region'], ['public_ip', 'Public IP'],
]

/** Everything the inventory records about one item, with its relationships and consoles. */
export default function CiDetail({ ci, byId, items, onSelect, links = true, children }) {
  const usedBy = items.filter((other) => other.depends_on.includes(ci.id) || other.hosted_on === ci.id)
  const related = (ids) => ids.map((id) => byId[id]).filter(Boolean)
  const list = (title, entries) => (entries.length > 0 && (
    <p>
      <span className="text-surface-500 mr-2">{title}</span>
      {entries.slice(0, 40).map((item) => (
        <button key={item.id} type="button" onClick={() => onSelect(item.id)} className="text-accent-cyan hover:underline mr-3">{item.name}</button>
      ))}
      {entries.length > 40 && <span className="text-surface-500">and {entries.length - 40} more</span>}
    </p>
  ))
  return (
    <div className="glass-card p-4 space-y-2 text-sm" aria-label={`Details of ${ci.name}`}>
      <h2 className="font-semibold text-surface-100">{ci.name} <span className="text-surface-500 font-normal">{kindLabel(ci.kind)}</span></h2>
      {ci.note && <p className="text-surface-400">{ci.note}</p>}
      {ci.impacted_by?.length > 0 && <p className="text-surface-300">Affected by {ci.impacted_by.join(', ')}</p>}
      {(ci.faults || []).map((f) => <p key={`${f.source}:${f.reason}`} className="text-accent-amber">{f.reason} ({f.lab})</p>)}
      <dl className="grid grid-cols-2 md:grid-cols-4 gap-x-4 gap-y-1">
        {FIELDS.filter(([key]) => ci[key]).map(([key, label]) => (
          <div key={key}><dt className="text-surface-500 text-xs">{label}</dt><dd className="text-surface-200 break-words">{ci[key]}</dd></div>
        ))}
        {ci.location && <div><dt className="text-surface-500 text-xs">Location</dt><dd className="text-surface-200">{locationText(ci)}</dd></div>}
      </dl>
      {ci.services?.length > 0 && <p className="text-surface-400">Services: {ci.services.join(', ')}</p>}
      {ci.aliases?.length > 0 && <p className="text-surface-400">Also known as {ci.aliases.join(', ')}</p>}
      {ci.interfaces?.length > 0 && (
        <p className="text-surface-400">Other addresses: {ci.interfaces.map((i) => `${i.ip} (${i.source})`).join(', ')}</p>
      )}
      {list('Depends on', related(ci.depends_on))}
      {list('Powered by', related(ci.powered_by || []))}
      {list('Runs on', related(ci.hosted_on ? [ci.hosted_on] : []))}
      {list('Used by', usedBy)}
      {links && ci.consoles?.length > 0 && (
        <p>
          <span className="text-surface-500 mr-2">Consoles</span>
          {ci.consoles.map((c) => <Link key={c.name} to={c.path} className="text-accent-cyan hover:underline mr-3">{c.name}</Link>)}
        </p>
      )}
      {links && (
        <p className="space-x-3">
          <Link to={`/cmdb?ci=${ci.id}`} className="text-accent-cyan hover:underline">CMDB record</Link>
          {ci.location && <Link to={`/datacenter-estate?ci=${ci.id}`} className="text-accent-cyan hover:underline">Show in datacenter</Link>}
        </p>
      )}
      {children}
    </div>
  )
}
