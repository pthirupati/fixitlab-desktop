/**
 * VS Code style editor over a repository that lives in the lab backend, with the lab terminal docked below.
 *
 * `files` is what is committed, `changes` is the working copy shared with the terminal (path -> text, or null when deleted).
 * "Save" writes the working copy; "Commit" publishes the open file. Unsaved text stays in the browser until then.
 */
import { useEffect, useState } from 'react'
import { FileCode, Folder, GitCommit, Plus, Save, Trash2 } from 'lucide-react'
import VsCodeWorkbench, { VscEditorTab, VscFileItem, VscPanelTab } from './VsCodeWorkbench'
import CodeEditor from './CodeEditor'
import { explorerRows, languageForPath } from './LabWorkspaceEditor'

const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key)
const DEFAULT_IDS = { tree: 'file-tree', file: 'file-', commit: 'commit-file', save: 'save-file' }

export default function RepoWorkbench({
  files, changes = {}, onSave, onCommit, onDelete, busy = false, terminal = null, sidebarTop = null, toolbarExtra = null,
  commitLabel = 'Commit', askMessage = true, initialPath = '', height = 640, ids = {}, scope = '',
}) {
  const id = { ...DEFAULT_IDS, ...ids }
  const [drafts, setDrafts] = useState({})
  const [active, setActive] = useState('')
  const [tabs, setTabs] = useState([])
  const [newPath, setNewPath] = useState('')
  const [message, setMessage] = useState('')

  const paths = [...new Set([...Object.keys(files), ...Object.keys(changes), ...Object.keys(drafts)])]
    .filter((p) => !(has(changes, p) && changes[p] === null && !has(drafts, p)))
    .sort()
  const first = paths.includes(initialPath) ? initialPath : paths[0] || ''
  const path = paths.includes(active) ? active : first
  const diskOf = (p) => (has(changes, p) ? changes[p] ?? '' : files[p] ?? '')
  const draft = drafts[path]
  const text = draft ? draft.text : diskOf(path)
  const stale = Boolean(draft) && draft.base !== diskOf(path) && draft.text !== diskOf(path)
  const unsaved = (p) => Boolean(drafts[p]) && drafts[p].text !== diskOf(p)
  const committable = Boolean(path) && (!has(files, path) || text !== files[path])
  const modified = paths.filter((p) => has(changes, p) || unsaved(p))
  const deleted = Object.keys(changes).filter((p) => changes[p] === null)

  // Unsaved text belongs to the branch it was typed on; the terminal below stays.
  useEffect(() => { setDrafts({}) }, [scope])
  useEffect(() => {
    if (path) setTabs((t) => (t.includes(path) ? t : [...t, path]))
  }, [path])

  const edit = (value) => setDrafts((d) => ({ ...d, [path]: { text: value, base: d[path]?.base ?? diskOf(path) } }))
  const drop = (p) => setDrafts((d) => {
    const next = { ...d }
    delete next[p]
    return next
  })
  const settle = async (call) => {
    const saved = path
    const res = await call()
    if (res && res.ok !== false) drop(saved)
    return res
  }
  const save = () => (unsaved(path) ? settle(() => onSave(path, text)) : null)
  const commit = async () => {
    const res = await settle(() => onCommit(path, text, message))
    if (res && res.ok !== false) setMessage('')
  }
  const addFile = (e) => {
    e.preventDefault()
    const p = newPath.trim().replace(/^\/+/, '')
    if (!p) return
    if (!paths.includes(p)) setDrafts((d) => ({ ...d, [p]: { text: '', base: '' } }))
    setActive(p)
    setNewPath('')
  }

  const sidebar = (
    <div className="space-y-2">
      {sidebarTop}
      <div data-testid={id.tree}>
        {explorerRows(paths).map((row) => (row.dir ? (
          <div key={`d:${row.path}`} className="flex items-center gap-1 px-2 py-0.5 text-[11px] text-[var(--vsc-muted)]" style={{ paddingLeft: 8 + row.depth * 10 }}>
            <Folder size={11} aria-hidden="true" /> {row.name}
          </div>
        ) : (
          <VscFileItem key={row.path} active={row.path === path} onClick={() => setActive(row.path)}>
            <span className="flex w-full items-center gap-1" style={{ paddingLeft: row.depth * 10 }} data-testid={`${id.file}${row.path}`}>
              <FileCode size={12} className="shrink-0" aria-hidden="true" />
              <span className="truncate" title={row.path}>{row.name}</span>
              {modified.includes(row.path) && <span className="ml-auto text-amber-400" aria-label="modified">M</span>}
            </span>
          </VscFileItem>
        )))}
      </div>
      {(modified.length > 0 || deleted.length > 0) && (
        <div className="border-t border-[var(--vsc-border)] px-2 pt-1 text-[11px]" data-testid="source-control">
          <p className="uppercase text-[10px] text-[var(--vsc-muted)]">Source control</p>
          {modified.map((p) => <p key={p} className="truncate">{unsaved(p) ? 'unsaved' : 'modified'}: {p}</p>)}
          {deleted.map((p) => <p key={p} className="truncate">deleted: {p}</p>)}
        </div>
      )}
      <form className="flex gap-1 px-2" onSubmit={addFile}>
        <input aria-label="New file path" value={newPath} onChange={(e) => setNewPath(e.target.value)} placeholder="dir/file.yml" spellCheck={false}
          className="min-w-0 flex-1 rounded border border-[var(--vsc-border)] bg-transparent px-1 text-[11px]" />
        <button type="submit" className="vsc-btn" aria-label="Add file" disabled={!newPath.trim()}><Plus size={12} /></button>
      </form>
    </div>
  )

  return (
    <div className="flex flex-col" style={{ height }} data-testid="repo-workbench">
      <VsCodeWorkbench
        sidebar={sidebar}
        sidebarHeader="Explorer"
        sidebarWidth={220}
        editorTabs={tabs.filter((t) => paths.includes(t)).map((t) => (
          <VscEditorTab key={t} active={t === path} onClick={() => setActive(t)}>
            {t.split('/').pop()}{unsaved(t) ? ' ●' : ''}
          </VscEditorTab>
        ))}
        editorToolbar={path ? (
          <div className="flex w-full flex-wrap items-center gap-1.5 text-[11px]">
            <span className="truncate font-mono" data-testid="active-path">{path}</span>
            {stale && (
              <span className="text-amber-400" role="status">
                Changed in the terminal. <button type="button" className="underline" onClick={() => drop(path)}>Reload</button>
              </span>
            )}
            <span className="ml-auto" />
            {toolbarExtra?.(path)}
            <button type="button" className="vsc-btn" disabled={busy || !unsaved(path)} onClick={save} data-testid={id.save}><Save size={12} /> Save</button>
            {askMessage && (
              <input aria-label="Commit message" value={message} onChange={(e) => setMessage(e.target.value)} placeholder={`Update ${path}`}
                className="w-48 rounded border border-[var(--vsc-border)] bg-transparent px-1.5 py-0.5" />
            )}
            <button type="button" className="vsc-btn" disabled={busy || !committable} onClick={commit} data-testid={id.commit}><GitCommit size={12} /> {commitLabel}</button>
            {unsaved(path) && <button type="button" className="vsc-btn" onClick={() => drop(path)}>Discard</button>}
            {onDelete && has(files, path) && (
              <button type="button" className="vsc-btn" disabled={busy} onClick={() => onDelete(path)} data-testid="delete-file"><Trash2 size={12} /> Delete</button>
            )}
          </div>
        ) : null}
        editor={path
          ? <CodeEditor value={text} language={languageForPath(path, text)} docPath={path} onChange={edit} onSave={save} fontSize={13} />
          : <p className="p-4 text-[12px]">No files.</p>}
        bottomPanel={terminal ? { height: 230, tabs: <VscPanelTab active>Terminal</VscPanelTab>, content: terminal } : null}
      />
    </div>
  )
}
