import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { itsmApi } from '../../api/itsm'

// Set once the learner has read what change control is.
export const EXPLAINED_KEY = 'fixitlab:change-control-explained'
const explained = () => { try { return localStorage.getItem(EXPLAINED_KEY) === '1' } catch { return true } }

const DRAFT_FIELDS = [
  ['justification', 'Why'], ['implementation_plan', 'What you will do'], ['backout_plan', 'How you undo it'],
  ['verification_plan', 'How you check it worked'], ['impact', 'Who is affected'],
]

const STAGES = {
  authorize: 'Waiting for approval',
  scheduled: 'Approved, not started',
  implement: 'Implementing',
  rejected: 'Not approved',
  closed: 'Closed',
  cancelled: 'Cancelled',
}

/**
 * The Raise change button of every lab and console: raise in one step, watch the simulated approvers, implement, close.
 * The panel opens only when the learner asks, so it never covers a console's controls by itself. The first-time
 * explanation goes into `noteSlot`, a place in the lab panel's own layout.
 */
export default function ChangeBar({ sessionId, noteSlot = null }) {
  const [data, setData] = useState(null)
  const [open, setOpen] = useState(false)
  const [picked, setPicked] = useState(null)
  const [review, setReview] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [draft, setDraft] = useState(null)
  const [firstTime, setFirstTime] = useState(() => !explained())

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
  const gotIt = () => {
    try { localStorage.setItem(EXPLAINED_KEY, '1') } catch { /* asked again next time */ }
    setFirstTime(false)
  }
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
  const toggle = (value) => {
    setDraft(null)
    setPicked(actions.includes(value) ? actions.filter((a) => a !== value) : [...actions, value])
  }
  const makeDraft = () => run(async () => {
    const res = await itsmApi.raiseSessionChange(sessionId, { draft: true, actions })
    setDraft(res.data.draft)
    gotIt()
  })
  const submit = () => run(async () => {
    await itsmApi.raiseSessionChange(sessionId, draft ? { ...draft, actions } : { actions })
    setDraft(null)
    gotIt()
  })

  // The first lab on a company system says what this is, before anything is refused.
  const unread = firstTime && !data.relaxed
  const note = (afterGotIt) => (
    <div role="note" className="rounded border border-accent-cyan/40 bg-accent-cyan/10 p-2 space-y-1.5 text-xs text-surface-200">
      <p className="font-semibold text-white">This lab is a company system</p>
      <p>
        Some actions, such as a reboot or editing a configuration file, are refused until a change is approved.
        That is not a fault in the app: at work you say what you will do, and how to undo it, before you do it.
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} className="btn-primary px-2.5 py-1 text-xs" onClick={() => { setOpen(true); makeDraft() }}>Draft the change for me</button>
        <button type="button" className="btn-secondary px-2.5 py-1 text-xs" onClick={() => { gotIt(); afterGotIt?.() }}>Got it</button>
      </div>
    </div>
  )

  return (
    <div className="fixed bottom-14 sm:bottom-9 right-3 z-[96] flex flex-col items-end gap-2">
      {open && (
        <section aria-label="Change control" className="w-80 max-w-[90vw] max-h-[70vh] overflow-y-auto rounded-lg border border-surface-700 bg-surface-900 p-3 space-y-2 shadow-xl text-xs text-surface-200">
          <p className="text-2xs uppercase tracking-wide text-amber-300">Modelled change management</p>
          {data.relaxed && (
            <p role="note" className="rounded border border-amber-400/50 bg-amber-400/10 p-2 text-amber-200">
              Change control is relaxed: major actions run without an approved change, and each one is noted on the incident.
              Nothing is approved for you. <Link to="/desktop" className="underline">Change this in Settings</Link>.
            </p>
          )}
          {unread && note(() => setOpen(false))}
          {current && (
            <>
              <p>
                <span className="font-mono text-accent-cyan">{current.number}</span> {STAGES[stage] || stage}
                {current.change.risk ? ` · risk ${current.change.risk}` : ''}
              </p>
              {current.change.assessed_impact && <p className="text-surface-400">{current.change.assessed_impact}</p>}
              <ul className="space-y-0.5">
                {(current.change.approvals || []).map((a) => (
                  <li key={a.role}>{a.role}: {a.name} (modelled) · {a.decision}</li>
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
              {draft && DRAFT_FIELDS.map(([key, label]) => (
                <label key={key} className="block">
                  <span className="text-surface-400">{label}</span>
                  <textarea rows={2} value={draft[key]} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} className="input-field w-full text-xs py-1" />
                </label>
              ))}
              {!draft && !unread && (
                <button type="button" disabled={busy} className="btn-secondary w-full py-1.5 text-xs" onClick={makeDraft}>Draft it for me</button>
              )}
              <button type="button" disabled={busy || !actions.length} className="btn-primary w-full py-1.5 text-xs disabled:opacity-50" onClick={submit}>
                {draft ? 'Submit for approval' : 'Raise change'}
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
            <button type="button" disabled={busy} className="btn-secondary px-2.5 py-1 text-2xs" onClick={() => step('cancel')}>Cancel change</button>
          )}
          {error && <p role="alert" className="text-[#FF8F73]">{error}</p>}
        </section>
      )}
      {unread && !open && noteSlot && createPortal(note(), noteSlot)}
      <button type="button" aria-expanded={open} className={`btn-secondary px-3 py-1.5 text-xs shadow-lg ${unread ? 'ring-2 ring-accent-cyan' : ''}`} onClick={() => { if (!open) load(); setOpen(!open) }}>
        {data.relaxed ? 'Change control relaxed' : current ? `${current.number}: ${STAGES[stage] || stage}` : 'Raise change'}
      </button>
    </div>
  )
}
