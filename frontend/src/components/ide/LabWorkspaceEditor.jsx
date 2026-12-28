/**
 * VS Code style editor for a lab whose files live in the lab backend.
 *
 * It only offers what the backend can really do: `load` and `save` are required,
 * `apply` is optional and shown only when given. Unsaved text is kept per
 * `draftKey`, so switching to another console page does not lose it.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { FileCode, Folder, Pencil, RotateCcw, Save, Trash2, Upload, X } from 'lucide-react'
import VsCodeWorkbench, { VscFileItem, VscPanelTab } from './VsCodeWorkbench'
import CodeEditor from './CodeEditor'

const drafts = new Map()

export function languageForPath(path, text = '') {
  const p = String(path || '').toLowerCase()
  if (/\.(ya?ml)$/.test(p)) return 'yaml'
  if (p.endsWith('.json')) return 'json'
  if (p.endsWith('.py')) return 'python'
  if (/\.(m?js|cjs)$/.test(p)) return 'javascript'
  if (p.endsWith('.tf')) return 'hcl'
  if (/\.(sh|bash)$/.test(p) || /^#!.*\b(ba|z)?sh\b/.test(String(text))) return 'shell'
  return 'text'
}

const isDirty = (buf) => !!buf && !buf.loading && buf.text !== buf.saved

/** Flat paths as explorer rows: each folder once, its files under it. */
export function explorerRows(paths) {
  const rows = []
  const seen = new Set()
  const sorted = [...paths].sort((a, b) => {
    const x = a.split('/')
    const y = b.split('/')
    for (let i = 0; i < Math.min(x.length, y.length); i += 1) {
      if (x[i] === y[i]) continue
      const xDir = i < x.length - 1
      const yDir = i < y.length - 1
      if (xDir !== yDir) return xDir ? -1 : 1
      return x[i].localeCompare(y[i])
    }
    return x.length - y.length
  })
  for (const path of sorted) {
    const parts = path.startsWith('/') ? [path] : path.split('/')
    for (let i = 0; i < parts.length - 1; i += 1) {
      const dir = parts.slice(0, i + 1).join('/')
      if (seen.has(dir)) continue
      seen.add(dir)
      rows.push({ dir: true, path: dir, name: parts[i], depth: i })
    }
    rows.push({ dir: false, path, name: parts[parts.length - 1], depth: parts.length - 1 })
  }
  return rows
}

export default function LabWorkspaceEditor({
  paths = [], load, save, apply, draftKey = '', testPrefix = 'lab', rootLabel = 'Files',
  busy = false, canCreate = true, terminal = null, renderToolbarExtra, height = '70vh', version,
  canApply, remove, rename,
}) {
  const restored = draftKey ? drafts.get(draftKey) : null
  const [buffers, setBuffers] = useState(() => restored?.buffers || {})
  const [tabs, setTabs] = useState(() => restored?.tabs || [])
  const [active, setActive] = useState(() => restored?.active || '')
  const [newName, setNewName] = useState('')
  const [output, setOutput] = useState('')
  const [panel, setPanel] = useState(terminal ? 'terminal' : 'output')
  const [working, setWorking] = useState(false)
  const [renaming, setRenaming] = useState(null) // the new name being typed for the open file
  const [confirmDelete, setConfirmDelete] = useState('')
  const loadRef = useRef(load)
  loadRef.current = load
  const buffersRef = useRef(buffers)
  buffersRef.current = buffers

  useEffect(() => {
    if (draftKey) drafts.set(draftKey, { buffers, tabs, active })
  }, [draftKey, buffers, tabs, active])

  const fetchInto = useCallback(async (path, { force = false } = {}) => {
    setBuffers((b) => (b[path] ? b : { ...b, [path]: { text: '', saved: '', loading: true } }))
    let res
    try {
      res = await loadRef.current(path)
    } catch (e) {
      res = { ok: false, error: e?.response?.data?.error || 'Could not read the file' }
    }
    setBuffers((b) => {
      // Never overwrite text the learner typed while the file was being read.
      if (!force && isDirty(b[path])) return b
      if (!res || res.ok === false) {
        const next = { ...b }
        delete next[path]
        return next
      }
      return { ...b, [path]: { text: res.text || '', saved: res.text || '' } }
    })
    if (!res || res.ok === false) setOutput(res?.error || `Could not read ${path}`)
  }, [])

  const openFile = useCallback((path) => {
    setTabs((t) => (t.includes(path) ? t : [...t, path]))
    setActive(path)
    if (!isDirty(buffersRef.current[path])) fetchInto(path)
  }, [fetchInto])

  /** Open text that is not a saved file yet (a new file, or a live object). */
  const openBuffer = useCallback((path, text = '') => {
    setTabs((t) => (t.includes(path) ? t : [...t, path]))
    setActive(path)
    setBuffers((b) => (isDirty(b[path]) ? b : { ...b, [path]: { text, saved: null } }))
  }, [])

  const firstPath = paths[0] || ''
  useEffect(() => {
    const current = active || firstPath
    if (current && !isDirty(buffersRef.current[current]) && buffersRef.current[current]?.saved !== null) openFile(current)
    // Only on mount and when the first file list arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [firstPath])

  // `version` changes when the backend's files change (for example from the
  // terminal); the open file is read again unless it has unsaved text.
  useEffect(() => {
    const open = buffersRef.current[active]
    if (version && open && open.saved != null && !isDirty(open)) fetchInto(active)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version])

  const buf = buffers[active]
  const dirty = isDirty(buf)
  const locked = busy || working

  const doSave = async (path, text) => {
    setWorking(true)
    try {
      const res = await save(path, text)
      if (res === false || res?.ok === false) {
        setOutput(res?.error || `Could not save ${path}`)
        setPanel('output')
        return false
      }
      setBuffers((b) => ({ ...b, [path]: { text: b[path]?.text ?? text, saved: text } }))
      setOutput(res?.message || `Saved ${path}`)
      return true
    } catch (e) {
      setOutput(e?.response?.data?.error || `Could not save ${path}`)
      setPanel('output')
      return false
    } finally {
      setWorking(false)
    }
  }

  const saveActive = (typed) => {
    if (!active || locked || !buf || buf.loading) return
    doSave(active, typeof typed === 'string' ? typed : buf.text)
  }

  const applyActive = async () => {
    if (!apply || !active || locked || !buf || buf.loading) return
    const path = active
    const text = buf.text
    if (!(await doSave(path, text))) return
    setWorking(true)
    setPanel('output')
    try {
      const res = await apply(path, text)
      setOutput(res?.output || res?.message || res?.error || (res?.ok === false ? 'Apply failed' : 'Applied'))
    } catch (e) {
      setOutput(e?.response?.data?.error || 'Apply failed')
    } finally {
      setWorking(false)
    }
  }

  const closeTab = (path) => {
    const rest = tabs.filter((t) => t !== path)
    setTabs(rest)
    // A closed tab keeps unsaved text: opening the file again brings it back.
    if (active === path) setActive(rest[rest.length - 1] || '')
  }

  /** Forget an open file (deleted or renamed), unsaved text included. */
  const discard = (path) => {
    setBuffers((b) => {
      const next = { ...b }
      delete next[path]
      return next
    })
    const rest = tabs.filter((t) => t !== path)
    setTabs(rest)
    if (active === path) setActive(rest[rest.length - 1] || '')
  }

  const fileOperation = async (operation, failure) => {
    setWorking(true)
    try {
      const res = await operation()
      if (res === false || res?.ok === false) {
        setOutput(res?.error || failure)
        setPanel('output')
        return false
      }
      setOutput(res?.message || 'Done')
      return true
    } catch (e) {
      setOutput(e?.response?.data?.error || failure)
      setPanel('output')
      return false
    } finally {
      setWorking(false)
    }
  }

  const removeActive = async () => {
    const path = active
    if (confirmDelete !== path) {
      setConfirmDelete(path)
      return
    }
    setConfirmDelete('')
    // A buffer that was never saved exists only here.
    if (buf?.saved === null || await fileOperation(() => remove(path), `Could not delete ${path}`)) discard(path)
  }

  const renameActive = async () => {
    const path = active
    const next = (renaming || '').trim()
    setRenaming(null)
    if (!next || next === path) return
    if (dirty && !(await doSave(path, buf.text))) return
    if (await fileOperation(() => rename(path, next), `Could not rename ${path}`)) {
      discard(path)
      openFile(next)
    }
  }

  const create = () => {
    const name = newName.trim()
    if (!name) return
    setNewName('')
    if (paths.includes(name)) openFile(name)
    else openBuffer(name, '')
  }

  const all = [...new Set([...paths, ...Object.keys(buffers).filter((p) => buffers[p]?.saved === null)])]
  const btn = 'inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] border border-slate-600 text-slate-200 hover:border-sky-400 disabled:opacity-40'

  return (
    <div className="flex flex-col min-h-0 text-left" style={{ height }} data-testid={`${testPrefix}-files`}>
      <VsCodeWorkbench
        className="flex-1 min-h-0"
        title={active ? `${active}${dirty ? ' (unsaved)' : ''}` : 'No file selected'}
        toolbar={(
          <>
            {renderToolbarExtra?.({ openBuffer, report: setOutput })}
            <button type="button" className={btn} disabled={locked || !active || buf?.saved === null} onClick={() => fetchInto(active, { force: true })} title="Discard changes and read the file again">
              <RotateCcw size={12} /> Reload
            </button>
            <button type="button" className={btn} disabled={locked || !dirty} onClick={() => saveActive()} data-testid={`${testPrefix}-file-save`}>
              <Save size={12} /> Save
            </button>
            {rename && active && buf?.saved != null && (renaming === null ? (
              <button type="button" className={btn} disabled={locked} onClick={() => setRenaming(active)}>
                <Pencil size={12} /> Rename
              </button>
            ) : (
              <span className="flex items-center gap-1">
                <input aria-label="Rename to" autoFocus value={renaming} onChange={(e) => setRenaming(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') renameActive(); if (e.key === 'Escape') setRenaming(null) }}
                  className="w-40 rounded border border-slate-600 bg-transparent px-1.5 py-1 text-[11px] text-slate-100" />
                <button type="button" className={btn} onClick={renameActive}>OK</button>
              </span>
            ))}
            {remove && active && (
              <button type="button" className={btn} disabled={locked} onClick={removeActive} onBlur={() => setConfirmDelete('')}>
                <Trash2 size={12} /> {confirmDelete === active ? 'Click again to delete' : 'Delete'}
              </button>
            )}
            {apply && (!canApply || !active || canApply(active)) && (
              <button type="button" className={btn} disabled={locked || !buf?.text?.trim()} onClick={applyActive} data-testid={`${testPrefix}-file-apply`}>
                <Upload size={12} /> Save and apply
              </button>
            )}
          </>
        )}
        sidebarHeader={rootLabel}
        sidebar={(
          <div className="py-1">
            {explorerRows(all).map((row) => (row.dir ? (
              <div key={`dir:${row.path}`} className="flex items-center gap-1 py-0.5 text-[11px] text-slate-400" style={{ paddingLeft: 8 + row.depth * 12 }}>
                <Folder size={12} className="shrink-0 opacity-70" />
                <span className="truncate">{row.name}</span>
              </div>
            ) : (
              <div key={row.path} style={{ paddingLeft: row.depth * 12 }}>
                <VscFileItem active={row.path === active} onClick={() => openFile(row.path)} className="w-full">
                  <FileCode size={13} className="shrink-0 opacity-70" />
                  <span className="truncate" title={row.path} data-testid={`${testPrefix}-file-${row.path}`}>{row.name}</span>
                  {isDirty(buffers[row.path]) && <span className="ml-auto text-amber-400" title="Unsaved changes">●</span>}
                </VscFileItem>
              </div>
            )))}
            {!all.length && <p className="px-3 py-2 text-[11px] text-slate-400">No files yet.</p>}
            {canCreate && (
              <div className="flex gap-1 px-2 pt-2">
                <input aria-label="New file name" value={newName} placeholder="new file"
                  onChange={(e) => setNewName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') create() }}
                  className="flex-1 min-w-0 rounded border border-slate-600 bg-transparent px-1.5 py-1 text-xs text-slate-100" />
                <button type="button" className={btn} disabled={!newName.trim()} onClick={create}>Add</button>
              </div>
            )}
          </div>
        )}
        editorTabs={tabs.length ? tabs.map((p) => (
          <span key={p} className={`vsc-editor-tab ${p === active ? 'active' : ''}`}>
            <button type="button" onClick={() => openFile(p)}>{p.split('/').pop()}{isDirty(buffers[p]) ? ' ●' : ''}</button>
            <button type="button" aria-label={`Close ${p}`} onClick={() => closeTab(p)}><X size={11} /></button>
          </span>
        )) : null}
        editor={buf && !buf.loading ? (
          <div className="h-full" data-testid={`${testPrefix}-file-editor`}>
            <CodeEditor
              docPath={active}
              value={buf.text}
              language={languageForPath(active, buf.text)}
              onChange={(text) => setBuffers((b) => ({ ...b, [active]: { ...b[active], text } }))}
              onSave={saveActive}
            />
          </div>
        ) : (
          <p className="p-4 text-xs text-slate-400">{active ? 'Reading the file…' : 'Choose a file in the explorer.'}</p>
        )}
        bottomPanel={{
          height: 230,
          tabs: (
            <>
              {terminal && <VscPanelTab active={panel === 'terminal'} onClick={() => setPanel('terminal')}>Terminal</VscPanelTab>}
              <VscPanelTab active={panel === 'output'} onClick={() => setPanel('output')}>Output</VscPanelTab>
            </>
          ),
          content: panel === 'terminal' && terminal
            ? <div className="h-full min-h-[170px]">{terminal}</div>
            : <pre className="whitespace-pre-wrap" data-testid={`${testPrefix}-file-output`}>{output || 'No output yet.'}</pre>,
        }}
      />
    </div>
  )
}
