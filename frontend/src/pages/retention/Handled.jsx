import { useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import { PageHeader } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { retentionApi } from '../../api/retention'
import { RetentionNav, useLoaded } from './shared'

export default function Handled() {
  usePageTitle('Incidents handled', 'A record of practice you can share')
  const [data, , body] = useLoaded(retentionApi.handled, 'Your incidents')
  const [name, setName] = useState('')

  const save = async (as) => {
    try {
      const url = URL.createObjectURL(await retentionApi.exportHandled(as, name))
      const a = document.createElement('a')
      a.href = url
      a.download = `practice-incident-record.${as}`
      a.click()
      URL.revokeObjectURL(url)
    } catch {
      toast.error('The file could not be written')
    }
  }

  return (
    <div className="space-y-4 animate-fade-in">
      <PageHeader eyebrow="Your progress" title="Incidents handled"
        subtitle="Save the faults you worked as one file, to show someone." />
      <RetentionNav here="/handled" />
      {body}
      {data && (
        <>
          <p className="glass-card p-3 text-xs text-surface-300 border border-accent-amber/30" data-testid="handled-statement">{data.statement}</p>
          <div className="glass-card p-4 space-y-3 text-sm">
            <p className="text-surface-200">
              {data.summary.handled} incidents handled, {data.summary.resolved} resolved, {data.summary.first_time_without_hints} on
              the first check without hints.
            </p>
            <label className="block text-xs text-surface-400">
              Your name on the file (optional)
              <input className="input-field mt-1 block w-64 text-sm" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
            </label>
            <div className="flex gap-2">
              <button type="button" className="btn-primary text-xs" disabled={!data.incidents.length} onClick={() => save('html')}>Save as web page</button>
              <button type="button" className="btn-secondary text-xs" disabled={!data.incidents.length} onClick={() => save('md')}>Save as text</button>
            </div>
            <p className="text-xs text-surface-500">The file holds titles, outcomes and counts. Your commands are not in it. Nothing is uploaded.</p>
          </div>
          {data.incidents.length === 0 ? (
            <p className="text-sm text-surface-400">Nothing yet. A fault-fixing lab appears here once you press Check on it.</p>
          ) : (
            <ul className="space-y-1">
              {data.incidents.map((i) => (
                <li key={i.slug} className="glass-card p-3 text-sm flex flex-wrap justify-between gap-2">
                  <Link to={`/scenarios/${i.slug}`} className="text-surface-100 hover:text-accent-cyan">{i.title}</Link>
                  <span className={`text-xs ${i.resolved ? 'text-accent-green' : 'text-accent-amber'}`}>
                    {i.resolved ? 'Resolved' : 'Not resolved'} · {i.technology} · {i.date}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  )
}
