import { useState } from 'react'

/** Change-control steps for a hung production guest: write findings, get the customer's approval, then close with a resolution note. */
export default function IncidentWorkflow({ workflow, busy, onAction }) {
  const [kind, setKind] = useState('findings')
  const [text, setText] = useState('')
  const submit = async () => {
    const res = await onAction('jira_add_note', { kind, note: text })
    if (res !== false) setText('')
  }
  return (
    <div className="mt-4 space-y-3" data-testid="incident-workflow">
      <p className="text-xs text-[#8fa5b8] m-0">
        {workflow.vm} serves live traffic. Change control: record what you observed, get the customer&apos;s approval, only then reset it.
      </p>
      {(workflow.notes || []).map((n) => (
        <div key={n.seq} className="vm-panel p-2 text-xs" data-testid={`incident-note-${n.kind}`}>
          <p className="text-[10px] uppercase text-[#8fa5b8] m-0">{n.kind} note</p>
          <p className="m-0 mt-1 text-[#e8edf2]">{n.text}</p>
        </div>
      ))}
      <label className="block text-xs text-[#8fa5b8]">Note type
        <select className="vm-input mt-1 w-full" value={kind} onChange={(e) => setKind(e.target.value)} data-testid="incident-note-kind">
          <option value="findings">Findings (before any change)</option>
          <option value="resolution">Resolution (after the change)</option>
        </select>
      </label>
      <textarea className="vm-input w-full min-h-[90px]" placeholder="What does the console show? What did you check?"
        aria-label="Incident note" value={text} onChange={(e) => setText(e.target.value)} data-testid="incident-note-text" />
      <button type="button" className="vm-btn vm-btn-blue w-full justify-center" disabled={busy || !text.trim()} onClick={submit}>
        Add note to incident
      </button>
      <button type="button" className="vm-btn vm-btn-green w-full justify-center" data-testid="incident-approval"
        disabled={busy || !!workflow.approved_seq} onClick={() => onAction('confirm_customer_reboot')}>
        {workflow.approved_seq ? '✓ Customer approved the reset' : 'Request customer approval'}
      </button>
    </div>
  )
}
