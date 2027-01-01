import { useState } from 'react'
import { PageHeader } from '../../components/design'
import { desktopApi, errMsg } from '../api'

const lines = (text) => text.split('\n').map((l) => l.trim()).filter(Boolean)

/** One question as the form holds it: lists are edited as one entry per line. */
const toForm = {
  choice_questions: (q) => ({ ...q, options: q.options.join('\n'), answer: q.answer.map((i) => i + 1).join(', ') }),
  case_questions: (q) => ({ ...q, accept: q.accept.join('\n') }),
  interview_questions: (q) => ({ ...q, keywords: q.keywords.join('\n') }),
}
const fromForm = {
  choice_questions: (q) => ({ ...q, options: lines(q.options), answer: String(q.answer).split(/[\s,]+/).filter(Boolean).map((n) => Number(n) - 1) }),
  case_questions: (q) => ({ ...q, accept: lines(q.accept) }),
  interview_questions: (q) => ({ ...q, level: Number(q.level), keywords: lines(q.keywords) }),
}

const KINDS = [
  {
    key: 'choice_questions', label: 'Multiple choice', blank: { objective: '', question: '', options: '', answer: '1', explanation: '' },
    fields: [['objective', 'Exam objective'], ['question', 'Question', 'area'], ['options', 'Options, one per line (2 to 6)', 'area'],
      ['answer', 'Number of the right option (several: 1, 3)'], ['explanation', 'Why', 'area']],
  },
  {
    key: 'case_questions', label: 'Typed answer', blank: { objective: '', evidence: '', question: '', accept: '', explanation: '' },
    fields: [['objective', 'Exam objective'], ['evidence', 'Evidence to read (command output, log, configuration)', 'area'],
      ['question', 'Question', 'area'], ['accept', 'Accepted answers, one per line', 'area'], ['explanation', 'Why', 'area']],
  },
  {
    key: 'interview_questions', label: 'Interview', blank: { technology: '', language: 'en', level: 2, question: '', follow_up: '', keywords: '' },
    fields: [['technology', 'Technology (for example Linux)'], ['language', 'Language', ['en', 'hi', 'te']], ['level', 'Level', [1, 2, 3]],
      ['question', 'Question', 'area'], ['follow_up', 'Follow-up question', 'area'], ['keywords', 'Words a good answer uses, one per line', 'area']],
  },
]

export default function QuestionEditor({ pack, onBack, onSaved }) {
  const [draft, setDraft] = useState(() => ({
    ...pack, ...Object.fromEntries(KINDS.map((k) => [k.key, pack[k.key].map(toForm[k.key])])),
  }))
  const [message, setMessage] = useState('')
  const [dirty, setDirty] = useState(false)
  const change = (next) => { setDraft(next); setDirty(true); setMessage('') }

  const save = async (e) => {
    e.preventDefault()
    const body = { ...draft, ...Object.fromEntries(KINDS.map((k) => [k.key, draft[k.key].map(fromForm[k.key])])) }
    delete body.read_only
    try {
      const saved = await desktopApi.saveQuestionPack({ pack: body, replace: true })
      setDirty(false)
      setMessage('Saved.')
      onSaved(saved)
    } catch (err) {
      setMessage(errMsg(err))
    }
  }

  const leave = () => { if (!dirty || window.confirm('Leave without saving your changes?')) onBack() }
  const text = (name, label) => (
    <label className="block text-sm text-surface-300">{label}
      <input className="input-field mt-1" value={draft[name]} maxLength={name === 'description' ? 1000 : 120}
        onChange={(e) => change({ ...draft, [name]: e.target.value })} />
    </label>
  )

  return (
    <form onSubmit={save} className="max-w-3xl mx-auto space-y-5">
      <button type="button" className="btn-secondary text-sm" onClick={leave}>Back to question banks</button>
      <PageHeader title={`Edit: ${pack.title}`} />
      {text('title', 'Title')}
      {text('description', 'Description')}
      {text('author', 'Author (goes with the exported file)')}
      {KINDS.map((kind) => (
        <section key={kind.key} aria-label={kind.label} className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-white font-semibold text-base m-0">{kind.label} ({draft[kind.key].length})</h2>
            <button type="button" className="btn-secondary text-sm"
              onClick={() => change({ ...draft, [kind.key]: [...draft[kind.key], { ...kind.blank }] })}>
              Add {kind.label.toLowerCase()} question
            </button>
          </div>
          {draft[kind.key].map((q, n) => {
            const set = (name, value) => change({ ...draft, [kind.key]: draft[kind.key].map((x, i) => (i === n ? { ...x, [name]: value } : x)) })
            return (
              <details key={q.id || `new-${n}`} open={!q.id} className="glass-card rounded-2xl p-4">
                <summary className="cursor-pointer text-sm text-white">{n + 1}. {q.question || 'New question'}</summary>
                <div className="space-y-2 mt-3">
                  {kind.fields.map(([name, label, type]) => (
                    <label key={name} className="block text-sm text-surface-300">{label}
                      {Array.isArray(type) ? (
                        <select className="input-field mt-1" value={q[name]} onChange={(e) => set(name, e.target.value)}>
                          {type.map((v) => <option key={v} value={v}>{v}</option>)}
                        </select>
                      ) : type === 'area' ? (
                        <textarea rows={name === 'evidence' || name === 'options' ? 4 : 2} className="input-field mt-1 text-sm"
                          value={q[name]} onChange={(e) => set(name, e.target.value)} />
                      ) : <input className="input-field mt-1" value={q[name]} onChange={(e) => set(name, e.target.value)} />}
                    </label>
                  ))}
                  <button type="button" className="btn-secondary text-sm text-red-300" aria-label={`Remove ${kind.label.toLowerCase()} question ${n + 1}`}
                    onClick={() => change({ ...draft, [kind.key]: draft[kind.key].filter((_, i) => i !== n) })}>Remove</button>
                </div>
              </details>
            )
          })}
        </section>
      ))}
      <div className="flex gap-3 items-center sticky bottom-0 py-3 bg-surface-950/90">
        <button type="submit" className="btn-primary text-sm">Save</button>
        <p role="status" className="text-sm text-surface-300 m-0">{message}</p>
      </div>
    </form>
  )
}
