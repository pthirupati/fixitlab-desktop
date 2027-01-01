import { useCallback, useEffect, useState } from 'react'
import { itsmApi } from '../../api/itsm'

const STAGES = {
  authorize: 'Waiting for approval',
  scheduled: 'Approved, not started',
  implement: 'Implementing',
  rejected: 'Not approved',
  closed: 'Closed',
  cancelled: 'Cancelled',
}

/** The Raise change button of every lab and console: raise in one step, watch the simulated approvers, implement, close. */
export default function ChangeBar({ sessionId }) {
  const [data, setData] = useState(null)
  const [open, setOpen] = useState(false)
  const [picked, setPicked] = useState(null)
  const [review, setReview] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    if (!sessionId) return
    itsmApi.getSessionChange(sessionId).then((r) => setData(r.data)).catch(() => {})
  }, [sessionId])
  useEffect(load, [load])

  const changes = data?.changes || []
  const current = [...changes].reverse().find((c) => !['closed', 'cancelled'].includes(c.change?.stage))
  const stage = current?.change?.stage
  useEffect(() => {
    if (stage !== 'authorize') return undefined
    const timer = setInterval(load, 2000)
    return () => clearInterval(timer)
  }, [stage, load])

  if (!data?.controlled) return null
  const actions = picked || data.suggested || []
  const run = async (call) => {
    setBusy(true)
    setError('')
    try {
      await call()
      load()
    } catch (e) {
      setError(e?.response?.data?.error || 'The change could not be updated.')
    } finally {
      setBusy(false)
    }
  }
  const step = (op, notes) => run(() => itsmApi.changeStep(current.id, op, notes))
  const toggle = (value) => setPicked(actions.includes(value) ? actions.filter((a) => a !== value) : [...actions, value])

  return (
    <div className="fixed bottom-14 sm:bottom-3 right-3 z-[96] flex flex-col items-end gap-2">
      {open && (
        <section aria-label="Change control" className="w-80 max-w-[90vw] max-h-[70vh] overflow-y-auto rounded-lg border border-surface-700 bg-surface-900 p-3 space-y-2 shadow-xl text-xs text-surface-200">
          <p className="text-[10px] uppercase tracking-wide text-amber-300">Simulated change management</p>
          {current && (
            <>
              <p>
                <span className="font-mono text-accent-cyan">{current.number}</span> {STAGES[stage] || stage}
                {current.change.risk ? ` · risk ${current.change.risk}` : ''}
              </p>
              {current.change.assessed_impact && <p className="text-surface-400">{current.change.assessed_impact}</p>}
              <ul className="space-y-0.5">
                {(current.change.approvals || []).map((a) => (
                  <li key={a.role}>{a.role}: {a.name} (simulated) · {a.decision}</li>
                ))}
              </ul>
              {(current.change.warnings || []).map((w) => <p key={w} className="text-amber-300">{w}</p>)}
              {stage === 'rejected' && (
                <ul className="list-disc pl-4 text-[#FF8F73]">
                  {(current.change.cab_reasons || []).map((r) => <li key={r}>{r}</li>)}
                </ul>
              )}
            </>
          )}
          {(!current || stage === 'rejected' || stage === 'implement') && (
            <fieldset className="space-y-1">
              <legend className="text-surface-400">{stage === 'implement' ? 'Need to cover more? Tick it and raise again.' : 'What the change covers'}</legend>
              <div className="grid grid-cols-2 gap-x-2">
                {(data.classes || []).filter((c) => !c.standard).map((c) => (
                  <label key={c.value} className="flex items-center gap-1" title={c.label}>
                    <input type="checkbox" checked={actions.includes(c.value)} onChange={() => toggle(c.value)} />
                    {c.value}
                  </label>
                ))}
              </div>
              <button type="button" disabled={busy || !actions.length} className="btn-primary w-full py-1.5 text-xs disabled:opacity-50" onClick={() => run(() => itsmApi.raiseSessionChange(sessionId, { actions }))}>
                Raise change
              </button>
            </fieldset>
          )}
          {stage === 'scheduled' && (
            <button type="button" disabled={busy} className="btn-primary w-full py-1.5 text-xs" onClick={() => step('start')}>Start implementation</button>
          )}
          {stage === 'implement' && (
            <div className="space-y-1.5">
              <textarea aria-label="Post-implementation review" rows={2} value={review} onChange={(e) => setReview(e.target.value)} placeholder="What did you check after the change?" className="input-field w-full text-xs py-1" />
              <button type="button" disabled={busy} className="btn-primary w-full py-1.5 text-xs" onClick={() => step('complete', review)}>Close change</button>
            </div>
          )}
          {current && (
            <button type="button" disabled={busy} className="btn-secondary px-2.5 py-1 text-[11px]" onClick={() => step('cancel')}>Cancel change</button>
          )}
          {error && <p role="alert" className="text-[#FF8F73]">{error}</p>}
        </section>
      )}
      <button type="button" aria-expanded={open} className="btn-secondary px-3 py-1.5 text-xs shadow-lg" onClick={() => { if (!open) load(); setOpen(!open) }}>
        {current ? `${current.number}: ${STAGES[stage] || stage}` : 'Raise change'}
      </button>
    </div>
  )
}
