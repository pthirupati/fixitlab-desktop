import { useEffect, useState } from 'react'
import { itsmApi } from '../../api/itsm'

/** The change calendar and the known-error knowledge base, both read from the learner's own records. */
export default function ChangeRecords() {
  const [calendar, setCalendar] = useState(null)
  const [articles, setArticles] = useState([])

  useEffect(() => {
    itsmApi.getCalendar().then((r) => setCalendar(r.data)).catch(() => {})
    itsmApi.getKnowledge().then((r) => setArticles(r.data?.articles || [])).catch(() => {})
  }, [])

  const changes = calendar?.changes || []
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="glass-card p-4 space-y-1 text-sm">
        <h2 className="font-semibold text-surface-100">Change calendar (simulated)</h2>
        {calendar?.freeze && <p className="text-surface-500">{calendar.freeze}</p>}
        {changes.slice(0, 20).map((c) => (
          <p key={c.id} className="text-surface-300">
            <span className="font-mono text-xs text-surface-500 mr-2">{c.number}</span>
            {c.short_description}
            <span className="text-surface-500 ml-2">
              {[c.change?.change_type, c.change?.stage, c.change?.risk && `risk ${c.change.risk}`].filter(Boolean).join(' · ')}
            </span>
            {(c.change?.warnings || []).map((w) => <span key={w} className="block text-xs text-accent-amber">{w}</span>)}
          </p>
        ))}
        {!changes.length && <p className="text-surface-500">No changes yet.</p>}
      </div>
      <div className="glass-card p-4 space-y-2 text-sm">
        <h2 className="font-semibold text-surface-100">Knowledge: known errors</h2>
        {articles.slice(0, 20).map((a) => (
          <details key={a.number}>
            <summary className="cursor-pointer text-surface-300">
              <span className="font-mono text-xs text-surface-500 mr-2">{a.number}</span>{a.title} ({a.status})
            </summary>
            <p className="text-surface-400">Root cause: {a.root_cause || 'still being investigated'}</p>
            {a.workaround && <p className="text-surface-400">Workaround: {a.workaround}</p>}
            {a.permanent_fix && <p className="text-surface-400">Permanent fix: {a.permanent_fix}</p>}
          </details>
        ))}
        {!articles.length && <p className="text-surface-500">Articles appear here from problem records.</p>}
      </div>
    </div>
  )
}
