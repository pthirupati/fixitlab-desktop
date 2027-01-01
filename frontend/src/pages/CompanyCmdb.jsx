import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { itsmApi } from '../api/itsm'
import ChangeRecords from '../components/company/ChangeRecords'
import CiDetail from '../components/company/CiDetail'
import SimulationNote from '../components/company/SimulationNote'
import { kindLabel, locationText, matches } from '../components/company/estate'
import { useCompany } from '../components/company/useCompany'
import { usePageTitle } from '../hooks/usePageTitle'

const PAGE = 100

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
  const [params] = useSearchParams()
  const [kind, setKind] = useState('')
  const [owner, setOwner] = useState('')
  const [site, setSite] = useState('')
  const [text, setText] = useState('')
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState(params.get('ci') || '')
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
  const filtered = data.items.filter((item) => (!kind || item.kind === kind) && (!owner || item.owner === owner)
    && (!site || item.site === site) && matches(item, text))
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE))
  const at = Math.min(page, pages - 1)
  const rows = filtered.slice(at * PAGE, (at + 1) * PAGE)
  const ci = byId[selected]
  const values = (key) => [...new Set(data.items.map((item) => item[key]).filter(Boolean))].sort()
  const filters = [
    ['Type', kind, setKind, values('kind'), kindLabel], ['Owner team', owner, setOwner, values('owner'), (v) => v],
    ['Site', site, setSite, values('site'), (v) => v],
  ]

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-surface-100">{data.company.name} CMDB</h1>
          <p className="text-sm text-surface-400">
            Every configuration item in the company and what depends on it. Machines held by a running lab show that lab&apos;s state.
          </p>
          <SimulationNote />
        </div>
        <div className="flex gap-2">
          <Link to="/service-operations" className="btn-secondary text-sm">Service operations</Link>
          <button type="button" onClick={load} className="btn-secondary text-sm">Refresh</button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <input
          type="search" aria-label="Search the CMDB" value={text} placeholder="Search name, IP, serial, model, service…"
          onChange={(e) => { setText(e.target.value); setPage(0) }} className="input-field text-sm py-1 w-72"
        />
        {filters.map(([label, value, set, options, show]) => (
          <select key={label} aria-label={label} value={value} onChange={(e) => { set(e.target.value); setPage(0) }}
            className="input-field text-sm py-1 w-44">
            <option value="">{label}: all</option>
            {options.map((v) => <option key={v} value={v}>{show(v)}</option>)}
          </select>
        ))}
        <span className="text-surface-500">{filtered.length} of {data.items.length} items</span>
      </div>

      {ci && (
        <CiDetail ci={ci} byId={byId} items={data.items} onSelect={setSelected}>
          {upkeep(ci) && <p className="text-surface-400">{upkeep(ci)}</p>}
          {ci.incident && <p className="text-surface-300">Covered by {ci.incident}</p>}
          {ci.status !== 'up' && !ci.incident && (
            <button type="button" className="btn-primary text-xs" onClick={() => act(() => itsmApi.raiseCompanyIncident(ci.id))}>
              Raise incident
            </button>
          )}
        </CiDetail>
      )}

      <div className="glass-card overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-surface-500">
              <th className="p-2">Name</th><th className="p-2">Type</th><th className="p-2">Address</th><th className="p-2">Location</th>
              <th className="p-2">Owner</th><th className="p-2">Status</th><th className="p-2">Patches / backup</th><th className="p-2">Running lab</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className={`border-t border-surface-800 ${selected === row.id ? 'bg-surface-800/60' : ''}`}>
                <td className="p-2">
                  <button type="button" onClick={() => setSelected(row.id)} className="text-accent-cyan hover:underline text-left">{row.name}</button>
                </td>
                <td className="p-2 text-surface-400">{kindLabel(row.kind)}</td>
                <td className="p-2 font-mono text-xs text-surface-400">{row.ip}</td>
                <td className="p-2 text-xs text-surface-400">{locationText(row)}</td>
                <td className="p-2 text-surface-400">{row.owner}</td>
                <td className={`p-2 ${STATUS_COLOUR[row.status] || 'text-accent-red'}`}>{row.status}</td>
                <td className="p-2 text-surface-400">{upkeep(row)}</td>
                <td className="p-2 text-surface-400">{row.lab}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="flex items-center gap-2 text-sm text-surface-400">
          <button type="button" className="btn-secondary text-xs" disabled={at === 0} onClick={() => setPage(at - 1)}>Previous</button>
          <span>Page {at + 1} of {pages}</span>
          <button type="button" className="btn-secondary text-xs" disabled={at >= pages - 1} onClick={() => setPage(at + 1)}>Next</button>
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
      <ChangeRecords />
    </div>
  )
}
