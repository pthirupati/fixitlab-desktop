import { useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronRight, Circle, CircleDot } from 'lucide-react'

const STATUS = [
  { id: 'todo', label: 'To do' },
  { id: 'in_progress', label: 'In progress' },
  { id: 'done', label: 'Done' },
]

function StatusIcon({ status }) {
  if (status === 'done') return <CheckCircle2 size={16} className="text-accent-green shrink-0" />
  if (status === 'in_progress') return <CircleDot size={16} className="text-accent-cyan shrink-0" />
  return <Circle size={16} className="text-surface-500 shrink-0" />
}

/** One ticket of a project: what to do, how it is checked, and its status. */
export default function TaskCard({ task, blockedBy, open, onToggle, onUpdate, onOpenLab, busy }) {
  const [saving, setSaving] = useState(false)
  const [showHint, setShowHint] = useState(false)
  const [notes, setNotes] = useState(task.notes || '')
  const check = task.check_lab
  const needsLab = !!check && !check.passed

  const save = async (patch) => {
    setSaving(true)
    try {
      await onUpdate(task, patch)
    } finally {
      setSaving(false)
    }
  }

  const attach = (event) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    const form = new FormData()
    form.append('screenshot', file)
    save(form)
  }

  return (
    <li className="rounded-lg border border-surface-800 bg-surface-900/60">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="w-full flex items-center gap-2.5 px-3 py-2.5 text-left text-sm"
      >
        <StatusIcon status={task.user_status} />
        <span className="text-surface-500 shrink-0 font-mono text-xs">{task.jira_key}</span>
        <span className="text-surface-200 flex-1">{task.title}</span>
        <span className="sr-only">{STATUS.find((s) => s.id === task.user_status)?.label}</span>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      </button>
      {open && (
        <div className="px-3 pb-3 space-y-3 text-sm">
          <p className="text-surface-300 whitespace-pre-wrap">{task.description}</p>
          {task.acceptance_criteria && (
            <div>
              <h4 className="text-xs font-semibold text-white mb-1">Acceptance criteria</h4>
              <p className="text-surface-400 whitespace-pre-wrap">{task.acceptance_criteria}</p>
            </div>
          )}
          {blockedBy && task.user_status !== 'done' && (
            <p className="text-xs text-accent-amber">Finish {blockedBy.jira_key} first: {blockedBy.title}</p>
          )}
          {task.hint && (showHint
            ? <p className="text-surface-400 whitespace-pre-wrap"><span className="font-semibold text-white">Hint: </span>{task.hint}</p>
            : <button type="button" className="text-xs text-accent-cyan hover:underline" onClick={() => setShowHint(true)}>Show hint</button>)}
          {check && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className={check.passed ? 'text-accent-green' : 'text-surface-400'}>
                {check.passed ? `Check passed: ${check.title}` : `To finish this task, pass the lab: ${check.title}`}
              </span>
              <button type="button" className="btn-secondary text-xs" disabled={busy} onClick={() => onOpenLab(check)}>
                Open lab
              </button>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label={`Status of ${task.jira_key}`}>
            {STATUS.map((s) => (
              <button
                key={s.id}
                type="button"
                aria-pressed={task.user_status === s.id}
                disabled={saving || (s.id === 'done' && (needsLab || !!blockedBy))}
                onClick={() => save({ status: s.id })}
                className={`px-3 py-1.5 rounded-lg border text-xs disabled:opacity-40 ${
                  task.user_status === s.id
                    ? 'border-accent-cyan bg-accent-cyan/15 text-white'
                    : 'border-surface-700 text-surface-300 hover:text-white'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>
          <label className="block">
            <span className="text-xs text-surface-500">Your notes</span>
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              onBlur={() => notes !== (task.notes || '') && save({ notes })}
              rows={2}
              maxLength={5000}
              className="mt-1 w-full rounded-lg bg-surface-950 border border-surface-800 px-2 py-1.5 text-sm text-surface-200"
            />
          </label>
          <div className="flex flex-wrap items-center gap-3 text-xs text-surface-400">
            <label className="cursor-pointer">
              <span className="text-accent-cyan hover:underline">{task.screenshot_url ? 'Replace screenshot' : 'Attach screenshot'}</span>
              <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" className="sr-only" onChange={attach} />
            </label>
            {task.screenshot_url && (
              <a href={task.screenshot_url} target="_blank" rel="noreferrer" className="hover:text-white">View screenshot</a>
            )}
          </div>
        </div>
      )}
    </li>
  )
}
