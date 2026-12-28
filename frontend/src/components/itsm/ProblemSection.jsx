import { useState } from 'react'
import { itsmApi } from '../../api/itsm'

const FIELDS = [
  ['root_cause', 'Root cause'],
  ['workaround', 'Workaround'],
  ['permanent_fix', 'Permanent fix'],
]

function ProblemForm({ problem, busy, onSave }) {
  const [form, setForm] = useState(() => Object.fromEntries(FIELDS.map(([k]) => [k, problem.problem?.[k] || ''])))
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSave({ ...form, resolve: false }) }} className="rounded border border-surface-800 bg-surface-950 p-2.5 space-y-2">
      {FIELDS.map(([key, label]) => (
        <label key={key} className="block text-[11px] text-surface-400">
          {label}
          <textarea rows={2} value={form[key]} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} className="input-field w-full text-xs py-1 mt-0.5 resize-y" />
        </label>
      ))}
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className="btn-secondary px-2.5 py-1 text-[11px]">Save investigation</button>
        <button type="button" disabled={busy} onClick={() => onSave({ ...form, resolve: true })} className="btn-primary px-2.5 py-1 text-[11px]">Resolve problem</button>
      </div>
    </form>
  )
}

/** Problem management on an incident: open a problem, record root cause, workaround and permanent fix. */
export default function ProblemSection({ ticket, onUpdated }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (ticket.ticket_type !== 'incident' || ticket.is_sub_ticket) return null
  const problem = (ticket.children || []).find((c) => c.ticket_type === 'problem' && c.state !== 'cancelled')

  const run = async (call) => {
    setBusy(true)
    setError('')
    try {
      const res = await call()
      onUpdated(res.data)
    } catch (e) {
      setError(e?.response?.data?.error || 'The problem record could not be updated.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="pt-2 border-t border-white/[0.06] space-y-2" aria-label="Problem management">
      <p className="text-[10px] uppercase tracking-wide text-surface-500">Problem management</p>
      {!problem && (
        <button type="button" disabled={busy} onClick={() => run(() => itsmApi.raiseProblem(ticket.id))} className="btn-secondary px-2.5 py-1 text-[11px]">
          Open a problem record
        </button>
      )}
      {problem && (
        <p className="text-xs text-surface-200"><span className="font-mono text-accent-cyan">{problem.number}</span> {problem.state_label}</p>
      )}
      {problem && problem.state !== 'resolved' && problem.state !== 'closed' && (
        <ProblemForm key={problem.id} problem={problem} busy={busy} onSave={(payload) => run(() => itsmApi.updateProblem(problem.id, payload))} />
      )}
      {problem?.problem?.root_cause && problem.state === 'resolved' && (
        <p className="text-[11px] text-surface-400">Root cause: {problem.problem.root_cause}</p>
      )}
      {error && <p role="alert" className="text-[11px] text-[#FF8F73]">{error}</p>}
    </div>
  )
}
