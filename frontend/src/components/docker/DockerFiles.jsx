import { useEffect, useState } from 'react'

/** Editor for the project folder of a graded Docker lab (Dockerfile, compose file, .env, .dockerignore, sources).
 *  Saving writes the file into the lab's host folder; docker build and docker compose read it from there. */
export default function DockerFiles({ files, onSave, busy }) {
  const names = Object.keys(files || {}).sort()
  const [current, setCurrent] = useState(names[0] || '')
  const [text, setText] = useState(files?.[names[0]]?.content ?? '')
  const [dirty, setDirty] = useState(false)
  const [newName, setNewName] = useState('')

  useEffect(() => {
    if (!dirty) setText(files?.[current]?.content ?? '')
  }, [files, current, dirty])

  const open = (name) => { setCurrent(name); setText(files?.[name]?.content ?? ''); setDirty(false) }
  const save = async () => { const r = await onSave(current, text); if (r !== false) setDirty(false) }
  const create = async () => {
    const n = newName.trim()
    if (!n) return
    const r = await onSave(n, '')
    if (r !== false) { setNewName(''); setCurrent(n); setText(''); setDirty(false) }
  }

  return (
    <div className="grid md:grid-cols-[200px_1fr] gap-3 h-full min-h-[60vh]" data-testid="docker-files">
      <div className="bg-white border border-slate-200 rounded p-2 overflow-auto">
        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">/srv/app</h4>
        <ul className="space-y-0.5">
          {names.map((n) => (
            <li key={n}>
              <button type="button" onClick={() => open(n)} data-testid={`docker-file-${n}`}
                className={`w-full text-left text-xs font-mono px-2 py-1 rounded ${n === current ? 'bg-sky-100 text-sky-900' : 'hover:bg-slate-100 text-slate-700'}`}>
                {n}
              </button>
            </li>
          ))}
        </ul>
        <div className="mt-3 flex gap-1">
          <input aria-label="New file name" className="flex-1 min-w-0 border border-slate-300 rounded px-1.5 py-1 text-xs bg-white text-slate-900" value={newName}
            onChange={(e) => setNewName(e.target.value)} placeholder="new file" />
          <button type="button" className="docker-btn-ghost" disabled={busy || !newName.trim()} onClick={create}>Add</button>
        </div>
      </div>
      <div className="flex flex-col bg-white border border-slate-200 rounded overflow-hidden">
        <div className="flex items-center justify-between px-3 py-2 border-b border-slate-200 bg-slate-50">
          <span className="text-xs font-mono text-slate-700">{current || 'No file selected'}{dirty ? ' (unsaved)' : ''}</span>
          <button type="button" className="docker-btn-primary px-3 py-1 text-xs" disabled={busy || !current || !dirty} onClick={save} data-testid="docker-file-save">Save</button>
        </div>
        <textarea aria-label={`Edit ${current}`} data-testid="docker-file-editor" className="flex-1 min-h-[50vh] p-3 font-mono text-[12px] leading-relaxed outline-none resize-none bg-white text-slate-900"
          value={text} spellCheck={false} disabled={!current}
          onChange={(e) => { setText(e.target.value); setDirty(true) }} />
      </div>
    </div>
  )
}
