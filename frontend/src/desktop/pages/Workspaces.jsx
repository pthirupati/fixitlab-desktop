import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { FolderOpen, Trash2 } from 'lucide-react'
import { PageHeader } from '../../components/design'
import { ConfirmDialog } from '../../components/ConfirmModal'
import { usePageTitle } from '../../hooks/usePageTitle'
import { authApi } from '../../api/auth'
import { desktopApi, errMsg } from '../api'

function Workspace({ ws, labs, onChange, onDelete }) {
  const [name, setName] = useState(ws.name)
  const [notes, setNotes] = useState(ws.notes)
  const [session, setSession] = useState('')
  const [message, setMessage] = useState('')
  const dirty = name.trim() !== ws.name || notes !== ws.notes

  const run = async (action, done) => {
    setMessage('')
    try {
      const result = await action()
      setMessage(typeof done === 'function' ? done(result) : done)
      await onChange()
    } catch (e) {
      setMessage(errMsg(e))
    }
  }

  return (
    <section aria-label={`Workspace ${ws.name}`} className="glass-card rounded-2xl p-5 space-y-3">
      <div className="flex flex-wrap gap-2 items-center">
        <input aria-label="Workspace name" className="input-field flex-1 min-w-[200px] !py-2 font-semibold" maxLength={80}
          value={name} onChange={(e) => setName(e.target.value)} />
        <button type="button" className="btn-secondary text-sm inline-flex items-center gap-2"
          onClick={() => run(() => desktopApi.openWorkspace(ws.id), 'Opened in your file manager.')}>
          <FolderOpen size={14} aria-hidden="true" /> Open folder
        </button>
        <button type="button" aria-label={`Delete ${ws.name}`} className="btn-secondary text-sm text-red-300" onClick={() => onDelete(ws)}>
          <Trash2 size={14} aria-hidden="true" />
        </button>
      </div>
      <p className="text-xs text-surface-500 m-0 break-all">{ws.path}</p>
      <textarea aria-label="Project notes" rows={3} className="input-field text-sm" maxLength={20000}
        placeholder="What are you working on?" value={notes} onChange={(e) => setNotes(e.target.value)} />
      {dirty && (
        <button type="button" className="btn-primary text-sm"
          onClick={() => run(() => desktopApi.updateWorkspace(ws.id, { name, notes }), 'Saved.')}>Save changes</button>
      )}
      <div className="flex flex-wrap gap-2 items-center">
        <select aria-label="Lab to copy into this workspace" className="input-field !w-auto flex-1 min-w-[220px] !py-2 text-sm"
          value={session} onChange={(e) => setSession(e.target.value)}>
          <option value="">{labs.length ? 'Choose a lab you have run…' : 'You have not run a lab yet'}</option>
          {labs.map((l) => (
            <option key={l.id} value={l.id}>{l.scenario} ({new Date(l.started_at).toLocaleString()})</option>
          ))}
        </select>
        <button type="button" className="btn-secondary text-sm" disabled={!session}
          onClick={() => run(() => desktopApi.exportLab(ws.id, session),
            (r) => `Copied ${r.files} file${r.files === 1 ? '' : 's'} into ${r.folder}.${r.skipped ? ` ${r.skipped} skipped (too large).` : ''}`)}>
          Copy lab files here
        </button>
      </div>
      <p role="status" className="text-sm text-surface-300 m-0">{message}</p>
      {ws.files.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm text-white">{ws.files.length} file{ws.files.length === 1 ? '' : 's'}</summary>
          {/* Focusable so the list can be scrolled with the keyboard. */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <ul className="mt-2 max-h-52 overflow-auto text-xs font-mono text-surface-400 pl-4" tabIndex={0}>
            {ws.files.map((f) => <li key={f.path}>{f.path}</li>)}
          </ul>
        </details>
      )}
    </section>
  )
}

/** Every past session, not just the newest page, so any lab's files can be copied. */
async function allLabSessions() {
  const rows = []
  for (let page = 1, pages = 1; page <= pages && page <= 100; page += 1) {
    const data = await authApi.getLabHistory({ page, page_size: 100 })
    rows.push(...(data.history ?? []))
    pages = data.total_pages ?? 1
  }
  return rows
}

export default function Workspaces() {
  usePageTitle('Workspaces', 'Your project folders on this computer')
  const [data, setData] = useState(null)
  const [labs, setLabs] = useState([])
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [doomed, setDoomed] = useState(null)

  const load = useCallback(async () => {
    try {
      setData(await desktopApi.workspaces())
    } catch (e) {
      setError(errMsg(e, 'Your workspaces could not be loaded'))
    }
  }, [])

  useEffect(() => {
    load()
    allLabSessions().then(setLabs)
      .catch(() => setError('Your lab history could not be loaded, so labs cannot be copied right now.'))
  }, [load])

  const create = async (e) => {
    e.preventDefault()
    setError('')
    try {
      await desktopApi.createWorkspace(name)
      setName('')
      await load()
    } catch (err) {
      setError(errMsg(err))
    }
  }

  const remove = async () => {
    try {
      await desktopApi.deleteWorkspace(doomed.id)
    } catch (e) {
      setError(errMsg(e))
    }
    setDoomed(null)
    await load()
  }

  return (
    <div className="max-w-3xl mx-auto flex flex-col gap-5 animate-fade-in">
      <PageHeader eyebrow="On this computer" title="Workspaces"
        subtitle="Folders for your own projects: notes and copies of your lab files that you can open with any program." />
      <form onSubmit={create} className="flex gap-2">
        <input aria-label="New workspace name" className="input-field !py-2" maxLength={80} value={name}
          onChange={(e) => setName(e.target.value)} placeholder="New workspace name" />
        <button type="submit" className="btn-primary text-sm shrink-0" disabled={!name.trim()}>Create workspace</button>
      </form>
      {error && <p role="alert" className="text-sm text-amber-300 m-0">{error}</p>}
      {!data && !error && <p className="text-sm text-surface-400 m-0">Loading…</p>}
      {data && data.workspaces.length === 0 && (
        <p className="text-sm text-surface-400 m-0">
          No workspaces yet. Create one, then copy the files from a <Link to="/scenarios" className="text-accent-cyan underline">lab</Link> into it.
        </p>
      )}
      {data?.workspaces.map((ws) => <Workspace key={ws.id} ws={ws} labs={labs} onChange={load} onDelete={setDoomed} />)}
      <ConfirmDialog open={!!doomed} onClose={() => setDoomed(null)} onConfirm={remove} danger confirmLabel="Delete"
        title="Delete this workspace?" message={`"${doomed?.name}" and every file in its folder will be permanently deleted.`} />
    </div>
  )
}
