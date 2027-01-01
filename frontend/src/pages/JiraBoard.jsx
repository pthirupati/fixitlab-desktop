import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { jiraApi } from '../api/jira'
import { usePageTitle } from '../hooks/usePageTitle'
import { StatusLozenge, PriorityIcon } from '../components/jira/JiraUi'

const COLUMNS = ['To Do', 'In Progress', 'On Hold', 'Done']
const TABS = [
  { key: 'board', label: 'Board' },
  { key: 'history', label: 'Finished runs' },
  { key: 'changes', label: 'Changes' },
]

const when = (iso) => (iso ? new Date(iso).toLocaleString() : '')

function Card({ item }) {
  return (
    <li className="glass-card p-3 space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <Link to={`/jira/${item.key}`} className="font-mono text-xs text-accent-cyan hover:underline">{item.key}</Link>
        <PriorityIcon priority={item.priority} />
      </div>
      <p className="text-sm text-surface-100 leading-snug">{item.summary}</p>
      <Link to={`/scenarios/${item.scenario.slug}`} className="text-xs text-surface-400 hover:text-accent-cyan block">
        {item.scenario.title}
      </Link>
      <p className="text-[11px] text-surface-500">Attempt {item.run_count} · {when(item.updated_at)}</p>
    </li>
  )
}

function Empty({ children }) {
  return <div className="glass-card p-8 text-center text-sm text-surface-400">{children}</div>
}

function History({ runs }) {
  if (!runs.length) return <Empty>No finished runs yet. When a lab ends, its ticket history is kept here.</Empty>
  return (
    <ul className="space-y-2">
      {runs.map((run) => (
        <li key={run.id} className="glass-card p-3">
          <details>
            <summary className="cursor-pointer flex flex-wrap items-center gap-2 text-sm">
              <span className="font-mono text-xs text-accent-cyan">{run.key}</span>
              <span className="text-surface-100">{run.scenario.title}</span>
              <StatusLozenge status={run.status} />
              <span className={`text-xs ${run.solved ? 'text-accent-green' : 'text-surface-500'}`}>
                {run.solved ? 'Solved' : 'Not solved'}
              </span>
              <span className="text-[11px] text-surface-500">Attempt {run.run_number} · {when(run.archived_at)}</span>
            </summary>
            <div className="mt-3 space-y-2">
              {run.comments.map((c, i) => (
                <div key={i} className="text-xs border-l-2 border-surface-700 pl-3">
                  <p className="text-surface-300 font-medium">{c.author} <span className="text-surface-500 font-normal">{when(c.created_at)}</span></p>
                  <p className="text-surface-400 whitespace-pre-wrap">{c.text}</p>
                </div>
              ))}
              {!run.comments.length && <p className="text-xs text-surface-500">No comments on this run.</p>}
            </div>
          </details>
        </li>
      ))}
    </ul>
  )
}

function Changes({ changes }) {
  if (!changes.length) return <Empty>No change requests yet. Labs under change control ask you to raise one before a reboot.</Empty>
  return (
    <ul className="space-y-2">
      {changes.map((c) => (
        <li key={c.id} className="glass-card p-3 flex flex-wrap items-center gap-2 text-sm">
          <span className="font-mono text-xs text-accent-cyan">{c.number}</span>
          <span className="text-surface-100">{c.summary}</span>
          <span className="text-xs text-surface-300">{c.stage || c.state_label}</span>
          {c.risk && <span className="text-xs text-surface-400">Risk: {c.risk}</span>}
          {c.scenario && (
            <Link to={`/scenarios/${c.scenario.slug}`} className="text-xs text-surface-400 hover:text-accent-cyan">{c.scenario.title}</Link>
          )}
          <span className="text-[11px] text-surface-500 ml-auto">{when(c.updated_at)}</span>
        </li>
      ))}
    </ul>
  )
}

export default function JiraBoard() {
  usePageTitle('Ticket Board')
  const [tab, setTab] = useState('board')
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)

  const load = useCallback(() => {
    setFailed(false)
    jiraApi.getBoard().then((res) => setData(res.data)).catch(() => setFailed(true))
  }, [])
  useEffect(() => { load() }, [load])

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-white">Ticket Board</h1>
        <p className="text-sm text-surface-400">Your incidents and change requests at FixItLab. <Link to="/team-chat" className="text-accent-cyan hover:underline">Team chat</Link></p>
      </div>
      <div className="flex gap-2" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={tab === t.key}
            onClick={() => setTab(t.key)}
            className={tab === t.key ? 'btn-primary px-3 py-1.5 text-sm' : 'btn-secondary px-3 py-1.5 text-sm'}
          >
            {t.label}
          </button>
        ))}
      </div>
      {failed && (
        <Empty>
          The board could not be loaded. <button type="button" onClick={load} className="text-accent-cyan underline">Try again</button>
        </Empty>
      )}
      {!failed && !data && <Empty>Loading…</Empty>}
      {!failed && data && tab === 'board' && (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {COLUMNS.map((name) => (
            <section key={name} aria-label={name}>
              <h2 className="text-xs uppercase tracking-wide text-surface-400 mb-2">{name} ({data.columns[name]?.length || 0})</h2>
              <ul className="space-y-2">
                {(data.columns[name] || []).map((item) => <Card key={item.key} item={item} />)}
              </ul>
            </section>
          ))}
        </div>
      )}
      {!failed && data && tab === 'history' && <History runs={data.history} />}
      {!failed && data && tab === 'changes' && <Changes changes={data.changes} />}
    </div>
  )
}
