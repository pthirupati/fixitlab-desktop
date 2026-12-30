import { useEffect, useRef, useState } from 'react'
import { Flag } from 'lucide-react'
import { certApi } from '../../api/certifications'

export function FlagButton({ flagged, title, onToggle }) {
  return (
    <button type="button" aria-pressed={flagged} aria-label={`Flag ${title} to come back to`} onClick={onToggle}
      className={`shrink-0 p-1.5 rounded ${flagged ? 'text-accent-amber' : 'text-surface-500 hover:text-white'}`}>
      <Flag size={14} fill={flagged ? 'currentColor' : 'none'} />
    </button>
  )
}

/** The last look before grading: what is solved, unsolved and flagged. */
export function ReviewBeforeSubmit({ scenarios, busy, onSubmit, onBack }) {
  const heading = useRef(null)
  useEffect(() => { heading.current?.focus() }, [])
  const unsolved = scenarios.filter((s) => !s.completed)
  return (
    <section aria-labelledby="exam-review" className="fx-panel p-6 mb-8">
      <h3 id="exam-review" ref={heading} tabIndex={-1} className="font-display font-semibold text-white mt-0">Review before you submit</h3>
      <p className="text-sm text-surface-400">
        {scenarios.length - unsolved.length} of {scenarios.length} labs solved, {scenarios.filter((s) => s.flagged).length} flagged.
      </p>
      <ul className="text-sm space-y-1">
        {scenarios.map((s) => (
          <li key={s.slug} className="flex justify-between gap-3">
            <span className="text-surface-200 truncate">{s.title}</span>
            <span className="text-xs text-surface-400 shrink-0">{s.completed ? 'Solved' : 'Not solved'}{s.flagged ? ' · flagged' : ''}</span>
          </li>
        ))}
      </ul>
      <div className="flex gap-2 mt-4">
        <button type="button" onClick={onSubmit} disabled={busy} className="btn-primary text-sm disabled:opacity-60">
          {busy ? 'Submitting…' : 'Submit for grading'}
        </button>
        <button type="button" onClick={onBack} className="btn-secondary text-sm">Back to the exam</button>
      </div>
    </section>
  )
}

/** Finished attempts of this track; refreshed when a new result arrives. */
export function AttemptHistory({ slug, refreshKey }) {
  const [attempts, setAttempts] = useState([])
  useEffect(() => {
    let active = true
    Promise.resolve(certApi.attempts?.(slug))
      .then((d) => { if (active) setAttempts(d?.attempts || []) })
      .catch(() => {})
    return () => { active = false }
  }, [slug, refreshKey])
  if (!attempts.length) return null
  return (
    <section aria-label="Attempt history" className="fx-panel p-5 mb-8">
      <h3 className="font-display font-semibold text-white mt-0 mb-2">Attempt history</h3>
      <ul className="list-none p-0 m-0 space-y-1">
        {attempts.map((a) => (
          <li key={a.id}>
            <details>
              <summary className="cursor-pointer text-sm text-surface-300">
                {new Date(a.started_at).toLocaleString()} · {a.score}% · {a.status}
              </summary>
              <ul className="text-xs text-surface-400">
                {a.scenarios.map((s) => <li key={s.slug}>{s.passed ? 'Solved' : 'Not solved'}: {s.title}{s.flagged ? ' (flagged)' : ''}</li>)}
              </ul>
            </details>
          </li>
        ))}
      </ul>
    </section>
  )
}
