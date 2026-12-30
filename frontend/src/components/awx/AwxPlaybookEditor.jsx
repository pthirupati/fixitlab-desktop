/* The playbook editor of the ungraded AWX console: the text a job template runs is the text the engine holds, saved with
   edit_playbook (requirements.yml with edit_requirements), so the next launch or sync works from what is written here. */
import { useState } from 'react'
import { FileCode, Save } from 'lucide-react'
import CodeEditor from '../ide/CodeEditor'
import { awxApi } from '../../api/awx'

const REQUIREMENTS = 'roles/requirements.yml'

export default function AwxPlaybookEditor({ project, playbooks = {}, run, sessionId, busy }) {
  const files = [...(project.playbooks || []).filter((name) => typeof playbooks[name] === 'string'), ...(project.requirements ? [REQUIREMENTS] : [])]
  const [open, setOpen] = useState('')
  const [drafts, setDrafts] = useState({})
  const [note, setNote] = useState('')
  if (!files.length) return null

  const path = files.includes(open) ? open : ''
  const stored = path === REQUIREMENTS ? project.requirements : playbooks[path] ?? ''
  const text = drafts[path] ?? stored
  const dirty = Boolean(path) && text !== stored

  const save = async (typed) => {
    const content = typeof typed === 'string' ? typed : text
    if (!path || busy || content === stored) return
    setNote('')
    const res = await run(() => (path === REQUIREMENTS
      ? awxApi.action(sessionId, 'edit_requirements', { project_id: project.id, content })
      : awxApi.action(sessionId, 'edit_playbook', { playbook: path, content })), 'Saved')
    if (!res || res.ok === false) return // the draft stays for another try
    setDrafts((all) => {
      const rest = { ...all }
      delete rest[path]
      return rest
    })
    if (res.will_fail) setNote(`A run of ${path} would still fail: ${res.failure_reason}`)
    else if (res.needs_sync) setNote('Saved. Sync the project to install what it lists.')
  }

  return (
    <div className="space-y-2" data-testid={`awx-playbooks-${project.id}`}>
      <div className="flex flex-wrap gap-1.5">
        {files.map((name) => (
          <button key={name} type="button" aria-pressed={name === path} onClick={() => { setOpen(name === path ? '' : name); setNote('') }}
            className={`px-2 py-1 border rounded text-xs font-mono inline-flex items-center gap-1 ${name === path ? 'border-red-400 text-red-700' : 'border-slate-300 text-slate-700'}`}>
            <FileCode size={12} /> {name}{drafts[name] !== undefined && drafts[name] !== (name === REQUIREMENTS ? project.requirements : playbooks[name]) ? ' ●' : ''}
          </button>
        ))}
      </div>
      {path && (
        <>
          <div className="h-72 border border-slate-300 rounded overflow-hidden">
            <CodeEditor docPath={path} value={text} language="yaml" onChange={(value) => setDrafts((all) => ({ ...all, [path]: value }))} onSave={save} />
          </div>
          <button type="button" className="awx-btn-launch !text-xs inline-flex items-center gap-1" disabled={busy || !dirty} onClick={() => save()}>
            <Save size={12} /> Save {path}
          </button>
        </>
      )}
      {note && <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded px-2 py-1" role="status">{note}</p>}
    </div>
  )
}
