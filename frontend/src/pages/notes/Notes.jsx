import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { notesApi } from '../../api/notes'
import LoadFailed from '../../components/LoadFailed'
import { usePageTitle } from '../../hooks/usePageTitle'

const newId = () => crypto.randomUUID()

export default function Notes() {
  usePageTitle('Notes')
  const [notes, setNotes] = useState(null)
  const [failed, setFailed] = useState(false)
  const [draft, setDraft] = useState(null)
  const [message, setMessage] = useState(null) // {error: bool, text}
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    setFailed(false)
    notesApi.list().then(setNotes).catch(() => setFailed(true))
  }, [])
  useEffect(load, [load])

  const changed = draft && (() => {
    const saved = notes?.find((n) => n.id === draft.id)
    return saved ? saved.title !== draft.title || saved.body !== draft.body : !!(draft.title || draft.body)
  })()
  const open = (note) => {
    if (changed && !window.confirm('Discard the changes to this note?')) return
    setMessage(null)
    setDraft(note)
  }

  const run = async (fn, fallback) => {
    setBusy(true); setMessage(null)
    try { await fn() } catch (e) {
      setMessage({ error: true, text: e?.response?.data?.error || e?.response?.data?.detail || fallback })
    } finally { setBusy(false) }
  }

  const save = (e) => {
    e.preventDefault()
    run(async () => {
      const saved = await notesApi.save(draft)
      setDraft(saved)
      setNotes((list) => [saved, ...(list ?? []).filter((n) => n.id !== saved.id)])
      setMessage({ text: saved.id === draft.id ? 'Saved.' : 'The note had changed elsewhere, so a copy was saved.' })
    }, 'Could not save the note. Your text is still here.')
  }

  const remove = () => {
    if (!window.confirm('Delete this note?')) return
    run(async () => {
      if (draft.version) await notesApi.remove(draft)
      setNotes((list) => list.filter((n) => n.id !== draft.id))
      setDraft(null)
    }, 'Could not delete the note.')
  }

  if (failed) return <LoadFailed what="your notes" onRetry={load} />
  return (
    <div className="max-w-5xl mx-auto">
      <div className="flex items-center justify-between gap-3 mb-4">
        <h1 className="text-2xl font-bold text-white m-0">Notes</h1>
        <button type="button" className="btn-primary text-sm" onClick={() => open({ id: newId(), title: '', body: '', scenario_slug: '' })}>New note</button>
      </div>
      <div className="grid md:grid-cols-[260px_1fr] gap-4">
        <ul className="list-none p-0 m-0 space-y-1" aria-label="Your notes">
          {(notes ?? []).map((n) => (
            <li key={n.id}>
              <button type="button" aria-current={draft?.id === n.id ? 'true' : undefined} onClick={() => open(n)}
                className={`w-full text-left rounded-lg px-3 py-2 text-sm truncate ${draft?.id === n.id ? 'bg-surface-800 text-white' : 'text-surface-300 hover:bg-surface-900'}`}>
                {n.title || n.body.slice(0, 40) || 'Untitled'}
              </button>
            </li>
          ))}
          {notes?.length === 0 && <li className="text-sm text-surface-500">No notes yet.</li>}
        </ul>
        {draft && (
          <form onSubmit={save} className="glass-card rounded-2xl p-4">
            <input className="input-field w-full" aria-label="Title" placeholder="Title" maxLength={200}
              value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
            <textarea className="input-field w-full mt-2 font-mono text-sm" aria-label="Note" rows={16}
              value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
            {draft.scenario_slug && <Link className="text-sm text-accent-cyan" to={`/scenarios/${draft.scenario_slug}`}>Open the lab</Link>}
            <div className="flex gap-2 mt-2">
              <button type="submit" className="btn-primary text-sm" disabled={busy}>Save</button>
              <button type="button" className="btn-secondary text-sm" disabled={busy} onClick={remove}>Delete</button>
            </div>
            {message && <p role={message.error ? 'alert' : 'status'} className={`text-sm mb-0 ${message.error ? 'text-amber-300' : 'text-emerald-300'}`}>{message.text}</p>}
          </form>
        )}
      </div>
    </div>
  )
}
