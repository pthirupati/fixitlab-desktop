import { useEffect, useState } from 'react'
import { itsmApi } from '../../api/itsm'

const ACTION_LABELS = {
  reboot: 'Reboot', poweroff: 'Power off', patch: 'Patch', deploy: 'Deploy', rollback: 'Rollback', delete: 'Delete',
  firewall: 'Firewall', network: 'Network', access: 'Access', database: 'Database', storage: 'Storage',
  restart: 'Restart a service', capacity: 'Add capacity', account: 'Account unlock or reset', config: 'Edit config or run a script',
}
const STAGE_LABELS = {
  rejected: 'Rejected by CAB',
  authorize: 'Waiting for approval',
  scheduled: 'Approved, waiting to start',
  implement: 'Implementing',
  closed: 'Closed',
  cancelled: 'Cancelled',
}
const FIELDS = [
  ['justification', 'Why is the change needed?'],
  ['implementation_plan', 'Implementation plan (every step, naming each action ticked above)'],
  ['backout_plan', 'Backout plan if it goes wrong'],
  ['verification_plan', 'How will you verify it?'],
  ['impact', 'Impacted service or users'],
]

function ChangeForm({ initial, required, busy, onSubmit }) {
  const [form, setForm] = useState(() => ({
    change_type: initial?.change_type || 'normal',
    actions: initial?.actions || required,
    planned_start: initial?.planned_start || '',
    planned_end: initial?.planned_end || '',
    ...Object.fromEntries(FIELDS.map(([k]) => [k, initial?.[k] || ''])),
  }))
  const set = (key, value) => setForm((f) => ({ ...f, [key]: value }))
  const toggle = (action) => set(
    'actions',
    form.actions.includes(action) ? form.actions.filter((a) => a !== action) : [...form.actions, action],
  )
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        // The picker gives local time; send it with its offset so the change window means the same on the server.
        const at = (v) => (v ? new Date(v).toISOString() : '')
        onSubmit({ ...form, planned_start: at(form.planned_start), planned_end: at(form.planned_end) })
      }}
      className="rounded border border-surface-800 bg-surface-950 p-2.5 space-y-2"
    >
      <div className="flex flex-wrap gap-3 text-[11px] text-surface-300">
        {required.map((a) => (
          <label key={a} className="flex items-center gap-1">
            <input type="checkbox" checked={form.actions.includes(a)} onChange={() => toggle(a)} />
            {ACTION_LABELS[a] || a}
          </label>
        ))}
        <label className="flex items-center gap-1">
          Type
          <select value={form.change_type} onChange={(e) => set('change_type', e.target.value)} className="input-field text-[11px] py-0.5">
            <option value="normal">Normal</option>
            <option value="emergency">Emergency</option>
          </select>
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        {[['planned_start', 'Planned start (optional)'], ['planned_end', 'Planned end (optional)']].map(([key, label]) => (
          <label key={key} className="block text-[11px] text-surface-400">
            {label}
            <input type="datetime-local" value={form[key]} onChange={(e) => set(key, e.target.value)} className="input-field w-full text-xs py-1 mt-0.5" />
          </label>
        ))}
      </div>
      {FIELDS.map(([key, label]) => (
        <label key={key} className="block text-[11px] text-surface-400">
          {label}
          <textarea rows={2} value={form[key]} onChange={(e) => set(key, e.target.value)} className="input-field w-full text-xs py-1 mt-0.5 resize-y" />
        </label>
      ))}
      <button type="submit" disabled={busy} className="btn-primary w-full py-1.5 text-xs disabled:opacity-50">Submit to CAB</button>
    </form>
  )
}

/** Change control on an incident: raise a change, see the CAB answer, then implement and review it. */
export default function ChangeSection({ ticket, onUpdated }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [review, setReview] = useState('')
  const required = ticket.change_required || []

  const changes = (ticket.children || []).filter((c) => c.ticket_type === 'change')
  const current = changes.find((c) => !['closed', 'cancelled'].includes(c.change?.stage))
  const stage = current?.change?.stage
  const ticketId = ticket.id
  useEffect(() => {
    if (stage !== 'authorize') return undefined
    const timer = setInterval(() => itsmApi.getTicket(ticketId).then((r) => onUpdated(r.data)).catch(() => {}), 2000)
    return () => clearInterval(timer)
  }, [stage, ticketId, onUpdated])
  if (!required.length) return null

  const run = async (call) => {
    setBusy(true)
    setError('')
    try {
      const res = await call()
      onUpdated(res.data)
    } catch (e) {
      setError(e?.response?.data?.error || 'The change could not be updated.')
    } finally {
      setBusy(false)
    }
  }
  const step = (op, notes) => run(() => itsmApi.changeStep(current.id, op, notes))

  return (
    <div className="pt-2 border-t border-white/[0.06] space-y-2" aria-label="Change control">
      <p className="text-[10px] uppercase tracking-wide text-surface-500">
        Change control: {required.map((a) => ACTION_LABELS[a] || a).join(', ')} needs an approved change
      </p>
      {stage === 'authorize' && (
        <ul className="text-[11px] text-surface-400">
          {(current.change.approvals || []).map((a) => <li key={a.role}>{a.role}: {a.name} (simulated) · {a.decision}</li>)}
        </ul>
      )}
      {current && (
        <p className="text-xs text-surface-200">
          <span className="font-mono text-accent-cyan">{current.number}</span> {STAGE_LABELS[stage] || stage}
          {current.change?.risk ? ` · risk ${current.change.risk}` : ''}
          {current.change?.planned_start ? ` · planned ${current.change.planned_start.replace('T', ' ')} to ${current.change.planned_end.replace('T', ' ')}` : ''}
        </p>
      )}
      {(current?.change?.warnings || []).map((w) => <p key={w} className="text-[11px] text-amber-300">{w}</p>)}
      {stage === 'rejected' && (
        <ul className="list-disc pl-4 text-[11px] text-[#FF8F73]">
          {(current.change.cab_reasons || []).map((r) => <li key={r}>{r}</li>)}
        </ul>
      )}
      {!ticket.is_closed && (!current || stage === 'rejected') && (
        <ChangeForm
          key={current?.id || 'new'}
          initial={current?.change}
          required={required}
          busy={busy}
          onSubmit={(form) => run(() => itsmApi.submitChange(ticket.id, form))}
        />
      )}
      {stage === 'scheduled' && (
        <button type="button" disabled={busy} onClick={() => step('start')} className="btn-primary w-full py-1.5 text-xs">
          Start implementation
        </button>
      )}
      {stage === 'implement' && (
        <div className="space-y-1.5">
          <p className="text-[11px] text-surface-400">The approved action is now allowed. When the service is healthy, write the review and close the change.</p>
          <textarea
            aria-label="Post-implementation review"
            rows={2}
            value={review}
            onChange={(e) => setReview(e.target.value)}
            placeholder="What did you check after the change?"
            className="input-field w-full text-xs py-1"
          />
          <button type="button" disabled={busy} onClick={() => step('complete', review)} className="btn-primary w-full py-1.5 text-xs">
            Close change
          </button>
        </div>
      )}
      {current && (
        <button type="button" disabled={busy} onClick={() => step('cancel')} className="btn-secondary px-2.5 py-1 text-[11px]">
          Cancel change
        </button>
      )}
      {error && <p role="alert" className="text-[11px] text-[#FF8F73]">{error}</p>}
    </div>
  )
}
