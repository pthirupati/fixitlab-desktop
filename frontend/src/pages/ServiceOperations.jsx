import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { itsmApi } from '../api/itsm'
import SimulationNote from '../components/company/SimulationNote'
import { usePageTitle } from '../hooks/usePageTitle'

const TABS = [['operations', 'Live operations'], ['levels', 'Service levels'], ['assets', 'Assets'],
  ['releases', 'Releases'], ['improvement', 'Continual improvement']]
const LIFECYCLES = ['in service', 'spare', 'repair', 'retired']
const TONE = { up: 'text-accent-green', degraded: 'text-accent-amber', down: 'text-accent-red' }
const ASSET_PAGE = 50

function Field({ label, value, onChange, wide }) {
  return (
    <input aria-label={label} placeholder={label} value={value} onChange={(e) => onChange(e.target.value)}
      className={`input-field text-xs py-1 ${wide ? 'w-full md:w-96' : 'w-56'}`} />
  )
}

function Card({ title, children }) {
  return (
    <section className="glass-card p-4 text-sm space-y-2">
      <h2 className="font-semibold text-surface-100">{title}</h2>
      {children}
    </section>
  )
}

function Button({ children, onClick, primary, disabled }) {
  return (
    <button type="button" disabled={disabled} onClick={onClick} className={`${primary ? 'btn-primary' : 'btn-secondary'} text-xs`}>
      {children}
    </button>
  )
}

function Incident({ incident, act }) {
  const [notes, setNotes] = useState('')
  const [cause, setCause] = useState({ root_cause: '', workaround: '', permanent_fix: '' })
  const [open, setOpen] = useState(false)
  const { problem } = incident
  return (
    <div className="border-t border-surface-800 pt-2 space-y-1" data-testid={`incident-${incident.number}`}>
      <p>
        <span className="font-mono text-xs text-surface-500 mr-2">{incident.number}</span>
        <span className="mr-2">P{incident.priority}</span>
        <span className="text-surface-100">{incident.short_description}</span>
        <span className="text-surface-500 ml-2">{incident.state_label} · {incident.assignment_group_label}</span>
        {incident.is_active && (
          <span className={`ml-2 ${incident.sla_breached ? 'text-accent-red' : 'text-surface-500'}`}>
            {incident.sla_breached ? 'SLA breached' : `SLA ${Math.max(0, Math.round((incident.sla_seconds_remaining || 0) / 60))} min left`}
          </span>
        )}
      </p>
      {incident.affected.length > 0 && <p className="text-surface-400">Affected: {incident.affected.join(', ')}</p>}
      {incident.recovery_order.length > 1 && <p className="text-surface-400">Recovery order: {incident.recovery_order.join(' → ')}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => setOpen(!open)}>{open ? 'Hide record' : 'Runbook and activity'}</Button>
        {incident.ci && <Link to={`/cmdb?ci=${incident.ci}`} className="text-accent-cyan hover:underline text-xs">{incident.ci_name}</Link>}
        {incident.state === 'new' && <Button onClick={() => act(() => itsmApi.transition(incident.id, 'in_progress'))}>Start work</Button>}
        {incident.is_active && (
          <>
            <Field label={`Resolution notes for ${incident.number}`} value={notes} onChange={setNotes} wide />
            <Button onClick={() => act(() => itsmApi.resolveCompanyIncident(incident.id, notes))}>Resolve</Button>
          </>
        )}
        {!problem && <Button onClick={() => act(() => itsmApi.raiseProblem(incident.id))}>Raise problem</Button>}
        {incident.is_active && incident.ci && (
          <Button onClick={() => act(() => itsmApi.raiseCompanyChange({ incident: incident.id, cis: [incident.ci] }))}>Raise change</Button>
        )}
      </div>
      {open && (
        <div className="space-y-1">
          <pre className="whitespace-pre-wrap text-xs text-surface-300">{incident.description}</pre>
          {(incident.notes || []).map((note) => (
            <p key={note.id} className="text-xs text-surface-400"><span className="text-surface-500 mr-2">{note.author}</span>{note.body}</p>
          ))}
        </div>
      )}
      {problem && (
        <div className="space-y-1">
          <p className="text-surface-400">{problem.number} · {problem.state_label}</p>
          {problem.state !== 'resolved' && problem.state !== 'closed' && (
            <div className="flex flex-wrap gap-2">
              <Field label={`Root cause for ${problem.number}`} value={cause.root_cause} onChange={(v) => setCause({ ...cause, root_cause: v })} />
              <Field label={`Workaround for ${problem.number}`} value={cause.workaround} onChange={(v) => setCause({ ...cause, workaround: v })} />
              <Field label={`Permanent fix for ${problem.number}`} value={cause.permanent_fix} onChange={(v) => setCause({ ...cause, permanent_fix: v })} />
              <Button onClick={() => act(() => itsmApi.updateProblem(problem.id, cause))}>Save</Button>
              <Button onClick={() => act(() => itsmApi.updateProblem(problem.id, { ...cause, resolve: true }))}>Resolve problem</Button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

const CHANGE_STAGES = { authorize: 'waiting for approval', scheduled: 'approved, not started', implement: 'implementing',
  rejected: 'not approved', closed: 'closed', cancelled: 'cancelled' }
const CHANGE_CLASSES = ['reboot', 'poweroff', 'patch', 'config', 'network', 'firewall', 'access', 'storage', 'database', 'delete']

function CompanyChange({ change, act }) {
  const [notes, setNotes] = useState('')
  const info = change.change || {}
  const live = ['authorize', 'scheduled', 'implement', 'rejected'].includes(info.stage)
  return (
    <div className="border-t border-surface-800 pt-2 space-y-1" data-testid={`change-${change.number}`}>
      <p>
        <span className="font-mono text-xs text-surface-500 mr-2">{change.number}</span>
        {change.short_description}
        <span className="text-surface-500 ml-2">{[CHANGE_STAGES[info.stage], info.risk && `risk ${info.risk}`, (info.actions || []).join(', ')].filter(Boolean).join(' · ')}</span>
      </p>
      {(info.warnings || []).map((w) => <p key={w} className="text-xs text-accent-amber">{w}</p>)}
      {info.stage === 'rejected' && (info.cab_reasons || []).map((r) => <p key={r} className="text-xs text-accent-red">{r}</p>)}
      {live && (
        <div className="flex flex-wrap items-center gap-2">
          {['authorize', 'scheduled'].includes(info.stage) && <Button onClick={() => act(() => itsmApi.changeStep(change.id, 'start'))}>Start</Button>}
          {info.stage === 'implement' && (
            <>
              <Field label={`Review of ${change.number}`} value={notes} onChange={setNotes} wide />
              <Button onClick={() => act(() => itsmApi.changeStep(change.id, 'complete', notes))}>Close change</Button>
            </>
          )}
          <Button onClick={() => act(() => itsmApi.changeStep(change.id, 'cancel'))}>Cancel change</Button>
        </div>
      )}
    </div>
  )
}

function Changes({ data, act }) {
  const [ci, setCi] = useState('')
  const [action, setAction] = useState('reboot')
  const [why, setWhy] = useState('')
  const [window, setWindow] = useState({ planned_start: '', planned_end: '' })
  const raise = () => act(() => itsmApi.raiseCompanyChange({ cis: [ci], actions: [action], justification: why, ...window }))
  return (
    <Card title="Company changes">
      <p className="text-surface-400">
        A failure drill, an asset change and a release deployment need an approved change in implementation that names the item.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Item to change" className="input-field text-xs py-1 w-72" value={ci} onChange={(e) => setCi(e.target.value)}>
          <option value="">Pick a configuration item</option>
          {data.targets.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          {data.assets.filter((a) => !data.targets.some((t) => t.id === a.id)).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
        <select aria-label="What the change does" className="input-field text-xs py-1 w-40" value={action} onChange={(e) => setAction(e.target.value)}>
          {CHANGE_CLASSES.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <Field label="Justification (optional)" value={why} onChange={setWhy} wide />
        {['planned_start', 'planned_end'].map((key) => (
          <input key={key} type="datetime-local" aria-label={key.replace('_', ' ')} className="input-field text-xs py-1 w-48"
            value={window[key]} onChange={(e) => setWindow({ ...window, [key]: e.target.value })} />
        ))}
        <Button primary disabled={!ci} onClick={raise}>Raise change</Button>
      </div>
      {(data.changes || []).map((change) => <CompanyChange key={change.id} change={change} act={act} />)}
    </Card>
  )
}

function Operations({ data, act }) {
  const [target, setTarget] = useState('')
  return (
    <>
      <Card title="Failure drill">
        <p className="text-surface-400">
          Break a company item to see what depends on it, what alerts and which incident follows. It needs a company change
          that names the item. A drill also reaches your running practice environments, never a scored lab.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Item to break" className="input-field text-xs py-1 w-72" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">Pick a configuration item</option>
            {data.targets.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.kind.replace(/_/g, ' ')}, {t.status})</option>)}
          </select>
          <Button primary disabled={!target} onClick={() => act(() => itsmApi.drill(target, 'down'))}>Fail it (simulated)</Button>
          <Button disabled={!target} onClick={() => act(() => itsmApi.drill(target, 'degraded'))}>Degrade it (simulated)</Button>
        </div>
        {data.drills.map((d) => (
          <p key={d.ci} className="text-surface-300">
            Drill running: {d.ci} {d.status}
            <span className="ml-2"><Button onClick={() => act(() => itsmApi.drill(d.ci, 'up'))}>Restore {d.ci}</Button></span>
          </p>
        ))}
      </Card>
      <Changes data={data} act={act} />
      <Card title={`Alerts (${data.alerts.length})`}>
        {data.alerts.length === 0 && <p className="text-surface-500">Every item is healthy.</p>}
        {data.alerts.slice(0, 100).map((a) => (
          <p key={a.ci} className="text-surface-300">
            <span className={`mr-2 ${TONE[a.status] || 'text-accent-red'}`}>{a.severity}</span>
            <Link to={`/cmdb?ci=${a.ci}`} className="text-accent-cyan hover:underline mr-2">{a.name}</Link>
            {a.summary}
            <span className="text-surface-500 ml-2">{[a.kind, a.incident, a.lab].filter(Boolean).join(' · ')}</span>
          </p>
        ))}
      </Card>
      {(data.lab_incidents || []).length > 0 && (
        <Card title="Running lab incidents">
          {data.lab_incidents.map((t) => (
            <p key={t.id} className="text-surface-300">
              <span className="font-mono text-xs text-surface-500 mr-2">{t.number}</span>
              <span className="mr-2">P{t.priority}</span>
              <Link to={`/lab/${t.session_id}`} className="text-accent-cyan hover:underline mr-2">{t.lab}</Link>
              <span className="text-surface-500">{t.state_label}</span>
            </p>
          ))}
        </Card>
      )}
      {(data.problem_suggestions || []).length > 0 && (
        <Card title="Repeated incidents">
          {data.problem_suggestions.map((s) => (
            <p key={s.ci} className="text-surface-300">
              {s.count} incidents on {s.name} ({s.incidents.join(', ')}).
              <span className="ml-2"><Button onClick={() => act(() => itsmApi.raiseProblem(s.ticket_id))}>Raise problem for {s.name}</Button></span>
            </p>
          ))}
        </Card>
      )}
      <Card title="Incidents">
        {data.incidents.length === 0 && <p className="text-surface-500">No incidents yet.</p>}
        {data.incidents.map((incident) => <Incident key={incident.id} incident={incident} act={act} />)}
      </Card>
    </>
  )
}

function Levels({ levels }) {
  return (
    <Card title="Service level management">
      <p className="text-surface-400">
        Measured over the last {levels.window_hours} hours from incident records. Resolved within target:{' '}
        {levels.resolution_compliance == null ? 'nothing resolved yet' : `${levels.resolution_compliance}% (${levels.resolved_in_target} of ${levels.resolved})`}.
        {' '}Open: {levels.open}, past their target: {levels.open_breached}.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-surface-500">
              {['Service', 'Tier', 'Now', 'Target', 'Availability', 'Minutes out', 'Incidents'].map((h) => <th key={h} className="p-2">{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {levels.services.map((s) => (
              <tr key={s.id} className="border-t border-surface-800">
                <td className="p-2">{s.name}</td>
                <td className="p-2">{s.tier}</td>
                <td className={`p-2 ${TONE[s.status]}`}>{s.status}</td>
                <td className="p-2">{s.target}%</td>
                <td className={`p-2 ${s.met ? 'text-accent-green' : 'text-accent-red'}`}>{s.availability}%</td>
                <td className="p-2">{s.downtime_minutes}</td>
                <td className="p-2">{s.incidents}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function Assets({ assets, act }) {
  const [text, setText] = useState('')
  const [page, setPage] = useState(0)
  const [picked, setPicked] = useState('')
  const [lifecycle, setLifecycle] = useState('repair')
  const [note, setNote] = useState('')
  const needle = text.trim().toLowerCase()
  const found = assets.filter((a) => !needle || [a.name, a.serial, a.asset_tag, a.model, a.lifecycle, a.owner]
    .join(' ').toLowerCase().includes(needle))
  const pages = Math.max(1, Math.ceil(found.length / ASSET_PAGE))
  const at = Math.min(page, pages - 1)
  const chosen = assets.find((a) => a.id === picked)
  const counts = LIFECYCLES.map((l) => `${assets.filter((a) => a.lifecycle === l).length} ${l}`).join(', ')
  return (
    <Card title={`Asset register (${assets.length})`}>
      <p className="text-surface-400">{counts}</p>
      <Field label="Search assets" value={text} onChange={(v) => { setText(v); setPage(0) }} />
      {chosen && (
        <div className="space-y-1 border-t border-surface-800 pt-2">
          <p className="text-surface-100">{chosen.name} · {chosen.asset_tag} · {chosen.lifecycle}</p>
          <div className="flex flex-wrap items-center gap-2">
            <select aria-label="New lifecycle" className="input-field text-xs py-1 w-40" value={lifecycle} onChange={(e) => setLifecycle(e.target.value)}>
              {LIFECYCLES.map((l) => <option key={l} value={l}>{l}</option>)}
            </select>
            <Field label="Reason" value={note} onChange={setNote} wide />
            <Button primary onClick={() => act(() => itsmApi.setAssetLifecycle(chosen.id, lifecycle, note))}>Record change</Button>
          </div>
          {chosen.history.map((h) => (
            <p key={h.at} className="text-xs text-surface-400">{new Date(h.at).toLocaleString()} {h.by}: {h.from} to {h.to}. {h.note}</p>
          ))}
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-surface-500">
              {['Asset', 'Tag', 'Serial', 'Model', 'Owner', 'Lifecycle', 'Status'].map((h) => <th key={h} className="p-2">{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {found.slice(at * ASSET_PAGE, (at + 1) * ASSET_PAGE).map((a) => (
              <tr key={a.id} className="border-t border-surface-800">
                <td className="p-2"><button type="button" className="text-accent-cyan hover:underline" onClick={() => setPicked(a.id)}>{a.name}</button></td>
                <td className="p-2">{a.asset_tag}</td>
                <td className="p-2 font-mono text-xs">{a.serial}</td>
                <td className="p-2">{a.vendor} {a.model}</td>
                <td className="p-2">{a.owner}</td>
                <td className="p-2">{a.lifecycle}</td>
                <td className={`p-2 ${TONE[a.status]}`}>{a.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex items-center gap-2 text-surface-400">
        <Button disabled={at === 0} onClick={() => setPage(at - 1)}>Previous</Button>
        <span>Page {at + 1} of {pages}</span>
        <Button disabled={at >= pages - 1} onClick={() => setPage(at + 1)}>Next</Button>
      </div>
    </Card>
  )
}

const RELEASE_STEPS = {
  planning: [['test', 'Record testing'], ['cancel', 'Cancel']],
  tested: [['deploy', 'Deploy (simulated)'], ['cancel', 'Cancel']],
  deployed: [['close', 'Close after review'], ['rollback', 'Roll back']],
}

function Release({ release, act }) {
  const [notes, setNotes] = useState('')
  const [change, setChange] = useState('')
  const info = release.release
  const steps = RELEASE_STEPS[info.stage] || []
  return (
    <div className="border-t border-surface-800 pt-2 space-y-1">
      <p>
        <span className="font-mono text-xs text-surface-500 mr-2">{release.number}</span>
        {release.short_description}
        <span className="text-surface-500 ml-2">{[info.stage.replace('_', ' '), info.cis.join(', '), info.planned_date].filter(Boolean).join(' · ')}</span>
      </p>
      <p className="text-surface-400">Changes: {info.changes.join(', ') || 'none linked'}. Backout: {info.backout}</p>
      {(release.notes || []).map((n) => <p key={n.id} className="text-xs text-surface-500">{n.body}</p>)}
      {steps.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <Field label={`Evidence for ${release.number}`} value={notes} onChange={setNotes} wide />
          {info.stage === 'tested' && <Field label={`Change number for ${release.number}`} value={change} onChange={setChange} />}
          {steps.map(([op, label]) => (
            <Button key={op} onClick={() => act(() => itsmApi.stepRelease(release.id, { op, notes, changes: change ? [change] : [] }))}>{label}</Button>
          ))}
        </div>
      )}
    </div>
  )
}

function Releases({ data, act }) {
  const blank = { name: '', ci: '', changes: '', plan: '', backout: '', planned_date: '' }
  const [form, setForm] = useState(blank)
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }))
  const create = () => act(async () => {
    const res = await itsmApi.createRelease({ ...form, cis: form.ci ? [form.ci] : [], changes: form.changes.split(/[\s,]+/).filter(Boolean) })
    setForm(blank)
    return res
  })
  return (
    <Card title="Release management">
      <p className="text-surface-400">A release is tested, deployed under an approved change in implementation, then reviewed or rolled back.</p>
      <div className="flex flex-wrap gap-2">
        <Field label="Release name" value={form.name} onChange={set('name')} />
        <select aria-label="Configuration item" className="input-field text-xs py-1 w-56" value={form.ci} onChange={(e) => set('ci')(e.target.value)}>
          <option value="">Configuration item</option>
          {data.targets.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
        <Field label="Change numbers (optional now)" value={form.changes} onChange={set('changes')} />
        <input type="date" aria-label="Planned date" className="input-field text-xs py-1 w-40" value={form.planned_date}
          onChange={(e) => set('planned_date')(e.target.value)} />
        <Field label="Deployment plan" value={form.plan} onChange={set('plan')} wide />
        <Field label="Backout plan" value={form.backout} onChange={set('backout')} wide />
        <Button primary onClick={create}>Plan release</Button>
      </div>
      {data.releases.length === 0 && <p className="text-surface-500">No releases yet.</p>}
      {data.releases.map((r) => <Release key={r.id} release={r} act={act} />)}
    </Card>
  )
}

function Improvement({ item, act }) {
  const [notes, setNotes] = useState('')
  return (
    <div className="border-t border-surface-800 pt-2 space-y-1">
      <p>
        <span className="font-mono text-xs text-surface-500 mr-2">{item.number}</span>
        {item.short_description}<span className="text-surface-500 ml-2">{item.state_label}</span>
      </p>
      {item.is_active && (
        <div className="flex flex-wrap items-center gap-2">
          {item.state === 'new' && <Button onClick={() => act(() => itsmApi.stepImprovement(item.id, 'start', ''))}>Start</Button>}
          <Field label={`Outcome for ${item.number}`} value={notes} onChange={setNotes} wide />
          {item.state === 'in_progress' && <Button onClick={() => act(() => itsmApi.stepImprovement(item.id, 'complete', notes))}>Complete</Button>}
          {item.state === 'new' && <Button onClick={() => act(() => itsmApi.stepImprovement(item.id, 'reject', notes))}>Reject</Button>}
        </div>
      )}
    </div>
  )
}

function Improvements({ data, act }) {
  const [title, setTitle] = useState('')
  return (
    <>
      <Card title="Suggested from incidents and dependencies">
        {data.suggestions.length === 0 && <p className="text-surface-500">Nothing to suggest.</p>}
        {data.suggestions.map((s) => (
          <p key={s.key} className="text-surface-300">
            {s.title}. <span className="text-surface-500 mr-2">{s.detail}</span>
            <Button onClick={() => act(() => itsmApi.createImprovement({ title: s.title, detail: s.detail, key: s.key }))}>Add to register</Button>
          </p>
        ))}
      </Card>
      <Card title="Continual improvement register">
        <div className="flex flex-wrap items-center gap-2">
          <Field label="What to improve" value={title} onChange={setTitle} wide />
          <Button primary onClick={() => act(() => itsmApi.createImprovement({ title }))}>Add</Button>
        </div>
        {data.improvements.map((item) => <Improvement key={item.id} item={item} act={act} />)}
      </Card>
      <p className="text-sm text-surface-400">
        Known errors from resolved problems are kept in the <Link to="/cmdb" className="text-accent-cyan hover:underline">CMDB</Link>.
      </p>
    </>
  )
}

export default function ServiceOperations() {
  usePageTitle('Service operations')
  const [data, setData] = useState(null)
  const [tab, setTab] = useState('operations')
  const [error, setError] = useState('')
  const [refusal, setRefusal] = useState('')
  const load = useCallback(() => {
    setError('')
    return itsmApi.getOperations()
      .then((res) => setData(res.data))
      .catch(() => setError('Could not load service operations.'))
  }, [])
  useEffect(() => { load() }, [load])

  const act = async (call) => {
    setRefusal('')
    try {
      await call()
      await load()
    } catch (e) {
      setRefusal(e?.response?.data?.error || 'That could not be done.')
    }
  }

  if (error) return <div className="glass-card p-8 text-center text-sm text-accent-red">{error}</div>
  if (!data) return <div className="glass-card p-8 text-center text-sm text-surface-400">Loading operations…</div>

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-surface-100">Service operations</h1>
          <p className="text-sm text-surface-400">Alerts, incidents, service levels, assets, releases and improvements of one company, read from one CMDB.</p>
        </div>
        <Button onClick={load}>Refresh</Button>
      </div>
      <SimulationNote />
      <div className="flex flex-wrap gap-2" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
            className={`${tab === key ? 'btn-primary' : 'btn-secondary'} text-sm`}>{label}</button>
        ))}
      </div>
      {refusal && <p role="alert" className="text-accent-red text-sm">{refusal}</p>}
      {tab === 'operations' && <Operations data={data} act={act} />}
      {tab === 'levels' && <Levels levels={data.service_levels} />}
      {tab === 'assets' && <Assets assets={data.assets} act={act} />}
      {tab === 'releases' && <Releases data={data} act={act} />}
      {tab === 'improvement' && <Improvements data={data} act={act} />}
    </div>
  )
}
