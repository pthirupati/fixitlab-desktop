import { useState } from 'react'
import { Link } from 'react-router-dom'
import { itsmApi } from '../api/itsm'
import { useCompany } from '../components/company/useCompany'
import { usePageTitle } from '../hooks/usePageTitle'

const KINDS = [
  ['', 'All'], ['service', 'Services'], ['vm', 'Virtual machines'], ['hypervisor', 'ESXi hosts'],
  ['k8s_cluster', 'Clusters'], ['k8s_node', 'Kubernetes nodes'], ['datastore', 'Datastores'],
  ['storage', 'Storage'], ['backup', 'Backup'],
]

const STATUS_COLOUR = { up: 'text-accent-green', degraded: 'text-accent-amber' }

// Patch and protection state as the running lab's consoles report it; empty when no lab holds the item.
function upkeep(ci) {
  const out = []
  if (ci.pending_patches != null) out.push(ci.pending_patches ? `${ci.pending_patches} patches pending` : 'patched')
  if (ci.backup) out.push(ci.backup === 'protected' ? 'backed up' : `backup ${ci.backup.replace(/_/g, ' ')}`)
  return out.join(', ')
}

const changeText = (e) => {
  if (e.change === 'added') return `appeared (${e.status})`
  if (e.change === 'removed') return 'was removed'
  return `went from ${e.previous} to ${e.status}`
}

export default function CompanyCmdb() {
  usePageTitle('Company CMDB')
  const { data, error, load } = useCompany()
  const [kind, setKind] = useState('')
  const [selected, setSelected] = useState('')
  const [notes, setNotes] = useState({})
  const [ticketError, setTicketError] = useState('')

  const act = async (call) => {
    setTicketError('')
    try {
      await call()
      load()
    } catch (e) {
      setTicketError(e?.response?.data?.error || 'The ticket could not be updated.')
    }
  }

  if (error) return <div className="glass-card p-8 text-center text-sm text-accent-red">{error}</div>
  if (!data) return <div className="glass-card p-8 text-center text-sm text-surface-400">Loading inventory…</div>

  const byId = Object.fromEntries(data.items.map((ci) => [ci.id, ci]))
  const rows = data.items.filter((ci) => !kind || ci.kind === kind)
  const ci = byId[selected]
  const usedBy = ci ? data.items.filter((other) => other.depends_on.includes(ci.id)) : []

  const links = (list) => (list.length
    ? list.map((item) => (
      <button key={item.id} type="button" onClick={() => { setKind(''); setSelected(item.id) }}
        className="text-accent-cyan hover:underline mr-3">{item.name}</button>
    ))
    : <span className="text-surface-500">None</span>)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-surface-100">{data.company.name} CMDB</h1>
          <p className="text-sm text-surface-400">
            Every configuration item in the company and what depends on it. Machines held by a running lab show that lab&apos;s state.
          </p>
        </div>
        <button type="button" onClick={load} className="btn-secondary text-sm">Refresh</button>
      </div>

      <div className="flex flex-wrap gap-2">
        {KINDS.map(([key, label]) => (
          <button key={key || 'all'} type="button" onClick={() => setKind(key)}
            className={`px-3 py-1 rounded-full text-xs border ${kind === key ? 'border-accent-cyan text-accent-cyan' : 'border-surface-700 text-surface-400'}`}>
            {label}
          </button>
        ))}
      </div>

      <div className="glass-card overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-surface-500">
              <th className="p-2">Name</th><th className="p-2">Type</th><th className="p-2">Address</th>
              <th className="p-2">Owner</th><th className="p-2">Status</th><th className="p-2">Patches / backup</th><th className="p-2">Running lab</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className={`border-t border-surface-800 ${selected === row.id ? 'bg-surface-800/60' : ''}`}>
                <td className="p-2">
                  <button type="button" onClick={() => setSelected(row.id)} className="text-accent-cyan hover:underline text-left">{row.name}</button>
                </td>
                <td className="p-2 text-surface-400">{row.kind.replace('_', ' ')}</td>
                <td className="p-2 font-mono text-xs text-surface-400">{row.ip}</td>
                <td className="p-2 text-surface-400">{row.owner}</td>
                <td className={`p-2 ${STATUS_COLOUR[row.status] || 'text-accent-red'}`}>{row.status}</td>
                <td className="p-2 text-surface-400">{upkeep(row)}</td>
                <td className="p-2 text-surface-400">{row.lab}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {ci && (
        <div className="glass-card p-4 space-y-2 text-sm">
          <h2 className="font-semibold text-surface-100">{ci.name}</h2>
          {ci.note && <p className="text-surface-400">{ci.note}</p>}
          {ci.impacted_by?.length > 0 && <p className="text-surface-300">Affected by {ci.impacted_by.join(', ')}</p>}
          {ci.serial && <p className="text-surface-400">Serial {ci.serial}</p>}
          {upkeep(ci) && <p className="text-surface-400">{upkeep(ci)}</p>}
          <p><span className="text-surface-500 mr-2">Depends on</span>{links(ci.depends_on.map((id) => byId[id]).filter(Boolean))}</p>
          <p><span className="text-surface-500 mr-2">Used by</span>{links(usedBy)}</p>
          {ci.status !== 'up' && (
            <button type="button" className="btn-primary text-xs" onClick={() => act(() => itsmApi.raiseCompanyIncident(ci.id))}>
              Raise incident
            </button>
          )}
        </div>
      )}

      {data.activity?.length > 0 && (
        <div className="glass-card p-4 text-sm space-y-1">
          <h2 className="font-semibold text-surface-100">Recent changes in your running labs</h2>
          {data.activity.map((e) => (
            <p key={e.id} className="text-surface-300">
              <span className="font-mono text-xs text-surface-500 mr-2">{new Date(e.at).toLocaleTimeString()}</span>
              {e.kind.replace(/_/g, ' ')} {e.name} {changeText(e)}
              <span className="text-surface-500 ml-2">{e.lab}</span>
            </p>
          ))}
        </div>
      )}

      {data.findings?.length > 0 && (
        <div className="glass-card p-4 text-sm space-y-1">
          <h2 className="font-semibold text-surface-100">Open security findings in your running labs</h2>
          {data.findings.map((f) => (
            <p key={f.id} className="text-surface-300">
              <span className="font-mono text-xs text-surface-500 mr-2">{f.host}</span>
              {f.title}
              <span className="text-surface-500 ml-2">{f.severity} · {f.lab}</span>
            </p>
          ))}
        </div>
      )}

      {data.machines?.length > 0 && (
        <div className="glass-card p-4 text-sm space-y-1">
          <h2 className="font-semibold text-surface-100">Every machine the consoles of your running labs hold</h2>
          {data.machines.map((m) => (
            <p key={m.name} className="text-surface-300">
              <span className={`mr-2 ${STATUS_COLOUR[m.status] || 'text-accent-red'}`}>{m.status}</span>
              {m.name}
              {m.aliases.length > 0 && <span className="text-surface-500"> ({m.aliases.join(', ')})</span>}
              <span className="font-mono text-xs text-surface-500 ml-2">{m.ip}</span>
              <span className="text-surface-500 ml-2">{m.platforms.join(', ')} · {m.lab}</span>
            </p>
          ))}
        </div>
      )}

      {data.protection?.length > 0 && (
        <div className="glass-card p-4 text-sm space-y-1">
          <h2 className="font-semibold text-surface-100">Cloud data protection in your running labs</h2>
          {data.protection.map((p) => (
            <p key={p.id} className="text-surface-300">
              <span className="font-mono text-xs text-surface-500 mr-2">{p.engine} {p.kind}</span>
              {p.name}
              <span className={`ml-2 ${p.protected ? 'text-surface-500' : 'text-accent-red'}`}>
                {p.protected ? p.how : `no ${p.how}`} · {p.lab}
              </span>
            </p>
          ))}
        </div>
      )}

      <div className="glass-card p-4 text-sm space-y-1">
        <h2 className="font-semibold text-surface-100">Open tickets and changes</h2>
        {data.tickets.map((t) => (
          <p key={t.number} className="text-surface-300">
            <span className="font-mono text-xs text-surface-500 mr-2">{t.number}</span>
            {t.scenario_slug
              ? <Link to={`/scenarios/${t.scenario_slug}`} className="hover:text-accent-cyan">{t.summary}</Link>
              : t.summary}
            <span className="text-surface-500 ml-2">{t.state.replace('_', ' ')}</span>
            {t.ci && (
              <span className="block mt-1">
                <input
                  aria-label={`Resolution notes for ${t.number}`}
                  value={notes[t.id] || ''}
                  onChange={(e) => setNotes((n) => ({ ...n, [t.id]: e.target.value }))}
                  placeholder="What did you do and check?"
                  className="input-field text-xs py-1 mr-2 w-72"
                />
                <button type="button" className="btn-secondary text-xs" onClick={() => act(() => itsmApi.resolveCompanyIncident(t.id, notes[t.id] || ''))}>
                  Resolve {t.number}
                </button>
              </span>
            )}
          </p>
        ))}
        {!data.tickets.length && <p className="text-surface-500">Nothing open.</p>}
        {ticketError && <p role="alert" className="text-accent-red">{ticketError}</p>}
      </div>

      {data.labs.some((lab) => lab.servers.length) && (
        <div className="glass-card p-4 text-sm space-y-1">
          <h2 className="font-semibold text-surface-100">Lab machines in your running labs</h2>
          {data.labs.filter((lab) => lab.servers.length).map((lab) => (
            <p key={lab.session_id} className="text-surface-400">
              <span className="text-surface-200 mr-2">{lab.title}</span>
              {lab.servers.map((s) => `${s.name} ${s.ip}`.trim()).join(', ')}
            </p>
          ))}
        </div>
      )}
    </div>
  )
}
