import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import toast from 'react-hot-toast'
import { Shield, FileCode, Lock, Play, RefreshCw, AlertTriangle, ChevronDown, ChevronRight, Terminal as TermIcon, Save, FilePlus, Trash2, Folder } from 'lucide-react'
import { secopsApi } from '../../api/secops'
import { useSimSession } from '../sim/shared'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import LabChromeBar from '../lab/LabChromeBar'
import CodeEditor from '../ide/CodeEditor'
import { simPanelRoot } from '../../utils/simLayout'
import '../../styles/lab-chrome.css'

const ACCENT = '#dc2626'

export function languageFor(path) {
  const p = String(path || '').toLowerCase()
  if (p.endsWith('.py')) return 'python'
  if (p.endsWith('.tf')) return 'hcl'
  if (p.endsWith('.json')) return 'json'
  if (p.endsWith('.yml') || p.endsWith('.yaml')) return 'yaml'
  if (p.endsWith('.md')) return 'markdown'
  if (p.endsWith('.html')) return 'html'
  if (p.endsWith('.conf') || p.endsWith('.toml') || p.endsWith('.sh') || p.includes('dockerfile') || p.endsWith('.txt') || p.endsWith('.manifest') || p.endsWith('.tsv') || p.endsWith('.cfg') || p.endsWith('.ini') || p.endsWith('.gitignore') || p.endsWith('.dockerignore') || /(^|\/)\.env/.test(p) || p.endsWith('codeowners')) return 'shell'
  return ''
}

/** Every engine action this component can send (asserted against the backend in tests). */
export const SECOPS_ACTIONS = ['save_files', 'run', 'set_active_file', 'delete_file']

export default function SecopsWorkbench(props) {
  const {
    sessionId, scenario, embedded = false, onExit, onStop, onHints, onCheck, onExtend, hintsLabel, checkDisabled, extendDisabled,
    onToggleTerminal, simTerminalOpen, vmwareHref = null,
  } = props
  const slug = scenario?.slug || ''
  const { state, setState, loading, error, refresh } = useSimSession(sessionId, slug, secopsApi)
  const [drafts, setDrafts] = useState({})
  const [active, setActive] = useState('')
  const [cmd, setCmd] = useState('')
  const [busy, setBusy] = useState(false)
  const [showTicket, setShowTicket] = useState(true)
  const [showTasks, setShowTasks] = useState(true)
  const [newPath, setNewPath] = useState(null)
  const saveTimer = useRef(null)
  const draftsRef = useRef({})
  const consoleEnd = useRef(null)

  useEffect(() => { draftsRef.current = drafts }, [drafts])
  useEffect(() => {
    if (state && !active) setActive(state.active_file || Object.keys(state.files || {})[0] || '')
  }, [state, active])
  // Scroll the log itself: scrollIntoView also scrolls the clipped lab layout and pushes its header out of view.
  useEffect(() => {
    const log = consoleEnd.current?.parentElement
    if (log) log.scrollTop = log.scrollHeight
  }, [state?.console?.length])
  useEffect(() => () => clearTimeout(saveTimer.current), [])

  const files = useMemo(() => state?.files || {}, [state?.files])
  const readonly = useMemo(() => new Set(state?.readonly || []), [state?.readonly])
  const paths = useMemo(() => Object.keys(files).sort((a, b) => (Number(a.includes('/')) - Number(b.includes('/'))) || a.localeCompare(b)), [files])
  const fileRows = useMemo(() => {
    const rows = []
    let last = []
    for (const p of paths) {
      const parts = p.split('/')
      const dirs = parts.slice(0, -1)
      let common = 0
      while (common < dirs.length && common < last.length && dirs[common] === last[common]) common += 1
      for (let i = common; i < dirs.length; i += 1) rows.push({ folder: dirs.slice(0, i + 1).join('/'), label: `${dirs[i]}/`, depth: i })
      rows.push({ path: p, label: parts[parts.length - 1], depth: dirs.length })
      last = dirs
    }
    return rows
  }, [paths])
  const valueOf = (p) => (drafts[p] !== undefined ? drafts[p] : (files[p] ?? ''))
  const dirty = Object.keys(drafts).filter((p) => drafts[p] !== files[p])

  const flush = useCallback(async () => {
    clearTimeout(saveTimer.current)
    const pending = {}
    for (const [p, v] of Object.entries(draftsRef.current)) if (v !== undefined) pending[p] = v
    if (!Object.keys(pending).length) return state
    const res = await secopsApi.saveFiles(sessionId, pending, active)
    if (res?.ok === false) { toast.error(res.error || 'Could not save'); return null }
    if (res?.state) { setState(res.state); setDrafts({}); draftsRef.current = {} }
    return res?.state || state
  }, [sessionId, active, setState, state])

  const onEdit = (path, v) => {
    if (readonly.has(path)) return
    setDrafts((d) => ({ ...d, [path]: v }))
    clearTimeout(saveTimer.current)
    saveTimer.current = setTimeout(() => { flush().catch(() => {}) }, 900)
  }

  const runCommand = async (line) => {
    const command = String(line || '').trim()
    if (!command || busy) return
    setBusy(true)
    try {
      const saved = await flush()
      if (saved === null) return
      const res = await secopsApi.run(sessionId, command)
      if (res?.ok === false) toast.error(res.error || 'Command failed')
      if (res?.state) setState(res.state)
      setCmd('')
    } catch {
      toast.error('Command failed')
    } finally {
      setBusy(false)
    }
  }

  const createFile = async () => {
    const path = String(newPath || '').trim().replace(/^\.?\//, '')
    if (!path) { setNewPath(null); return }
    if (files[path] !== undefined) { toast.error(`${path} already exists`); return }
    setBusy(true)
    try {
      const res = await secopsApi.saveFiles(sessionId, { [path]: '' }, path)
      if (res?.ok === false) { toast.error(res.error || 'Could not create the file'); return }
      if (res?.state) setState(res.state)
      setActive(path)
      setNewPath(null)
    } catch {
      toast.error('Could not create the file')
    } finally {
      setBusy(false)
    }
  }

  const deleteActive = async () => {
    if (!active || readonly.has(active) || busy) return
    if (typeof window !== 'undefined' && !window.confirm(`Delete ${active} from the project?`)) return
    setBusy(true)
    try {
      const res = await secopsApi.deleteFile(sessionId, active)
      if (res?.ok === false) { toast.error(res.error || 'Could not delete the file'); return }
      if (res?.state) {
        setState(res.state)
        setDrafts((d) => { const n = { ...d }; delete n[active]; return n })
        setActive(res.state.active_file || Object.keys(res.state.files || {})[0] || '')
      }
    } catch {
      toast.error('Could not delete the file')
    } finally {
      setBusy(false)
    }
  }

  const chromeProps = {
    onHints, onCheck, onExtend, onStop, onBackToTerminal: onExit || onToggleTerminal, hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : (onExit ? 'Close' : 'Terminal'), vmwareHref,
  }
  const title = {
    'devsecops-supplychain': 'DevSecOps Supply Chain Workbench', devops: 'DevOps Delivery Workbench', gitops: 'GitOps Workbench',
    ansible: 'Ansible Workbench', soc: 'SOC Workbench', cybersecurity: 'Cybersecurity Range',
    java: 'Java Project Workbench', html: 'Web Deployment Workbench', terraform: 'Terraform Workbench',
  }[state?.technology] || 'Security Workbench'

  if (loading) {
    return (
      <div className={simPanelRoot(embedded, 'flex flex-col bg-[#0b1220] text-slate-300')}>
        <LabChromeBar icon={Shield} title={title} subtitle={slug} accent={ACCENT} {...chromeProps} />
        <p className="p-8 text-sm">Loading the workbench…</p>
      </div>
    )
  }
  if (error || !state) {
    return (
      <div className={simPanelRoot(embedded, 'flex flex-col bg-[#0b1220]')}>
        <LabChromeBar icon={Shield} title={title} subtitle={slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex flex-col items-center justify-center gap-3 p-6 text-center">
          <AlertTriangle className="text-amber-400" size={32} aria-hidden />
          <p className="text-sm text-slate-300">{error || 'Could not load the workbench state.'}</p>
          <button type="button" onClick={() => refresh()} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-red-500/40 text-red-300 text-sm"><RefreshCw size={14} /> Retry</button>
        </div>
      </div>
    )
  }
  const lab = state.lab
  return (
    <div className={simPanelRoot(embedded, 'flex flex-col bg-[#0b1220] text-slate-200')} data-testid="secops-workbench">
      <LabChromeBar icon={Shield} title={title} subtitle={lab?.title || scenario?.title || slug} accent={ACCENT} {...chromeProps} />
      <div className="flex flex-1 min-h-0">
        <nav className="w-36 xl:w-56 shrink-0 border-r border-slate-700/60 bg-[#0d1626] overflow-y-auto text-[12px]" aria-label="Project files" data-testid="secops-files">
          <div className="flex items-center gap-1 px-3 py-2 text-[10px] uppercase tracking-wide text-slate-400">
            <span>Project</span>
            <span className="ml-auto flex items-center gap-1 normal-case">
              <button type="button" title="New file" aria-label="New file" data-testid="secops-new-file" disabled={busy} onClick={() => setNewPath('')}
                className="p-1 rounded text-slate-300 hover:bg-slate-700/60 disabled:opacity-40"><FilePlus size={13} /></button>
              <button type="button" title="Delete the open file" aria-label="Delete the open file" data-testid="secops-delete-file" disabled={busy || !active || readonly.has(active)} onClick={deleteActive}
                className="p-1 rounded text-slate-300 hover:bg-slate-700/60 disabled:opacity-30"><Trash2 size={13} /></button>
            </span>
          </div>
          {newPath !== null && (
            <form className="px-2 pb-2" onSubmit={(e) => { e.preventDefault(); createFile() }}>
              <input autoFocus aria-label="New file path" data-testid="secops-new-file-input" value={newPath} onChange={(e) => setNewPath(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') setNewPath(null) }}
                placeholder="path/to/file.yml" spellCheck={false}
                className="w-full rounded border border-slate-600 bg-[#070d19] px-2 py-1 font-mono text-[11px] text-slate-100 placeholder:text-slate-600 outline-none focus:border-sky-500" />
              <div className="mt-1 text-[10px] text-slate-500">Enter to create, Esc to cancel</div>
            </form>
          )}
          {fileRows.map((row) => row.folder ? (
            <div key={`d:${row.folder}`} className="flex items-center gap-1.5 px-3 pt-2 pb-0.5 text-[10px] uppercase tracking-wide text-slate-500" style={{ paddingLeft: 12 + row.depth * 10 }}>
              <Folder size={10} aria-hidden /><span className="truncate">{row.label}</span>
            </div>
          ) : (
            <button key={row.path} type="button" data-testid={`secops-file-${row.path}`} onClick={() => { setActive(row.path); secopsApi.action(sessionId, 'set_active_file', { path: row.path }).catch(() => {}) }}
              className={`flex w-full items-center gap-1.5 py-1.5 pr-3 text-left hover:bg-slate-700/40 ${active === row.path ? 'bg-slate-700/60 text-white' : 'text-slate-300'}`} style={{ paddingLeft: 12 + row.depth * 10 }}>
              {readonly.has(row.path) ? <Lock size={11} className="text-slate-500 shrink-0" aria-label="read-only" /> : <FileCode size={11} className="text-sky-400 shrink-0" />}
              <span className="truncate" title={row.path}>{row.label}</span>{drafts[row.path] !== undefined && drafts[row.path] !== files[row.path] ? <span className="ml-auto text-amber-400">●</span> : null}
            </button>
          ))}
        </nav>
        <div className="flex flex-col flex-1 min-w-0">
          {lab && (
            <div className="border-b border-slate-700/60 bg-[#101a2e] text-[12px]">
              <button type="button" className="flex w-full items-center gap-1 px-3 py-1.5 text-left text-slate-300" onClick={() => setShowTicket((v) => !v)} aria-expanded={showTicket}>
                {showTicket ? <ChevronDown size={13} /> : <ChevronRight size={13} />} Ticket and how this lab is graded
              </button>
              {showTicket && (
                <div className="px-4 pb-3 space-y-1.5" data-testid="secops-ticket">
                  <p className="text-slate-200">{lab.ticket}</p>
                  {lab.grading && <p className="text-slate-400"><strong className="text-slate-300">Graded by:</strong> {lab.grading}</p>}
                  <details><summary className="cursor-pointer text-slate-400">Honest limitations ({(lab.limitations || []).length})</summary>
                    <ul className="list-disc pl-5 text-slate-400 mt-1">{(lab.limitations || []).map((l, i) => <li key={i}>{l}</li>)}</ul></details>
                </div>
              )}
            </div>
          )}
          <div className="flex items-center gap-2 px-3 py-1 text-[11px] border-b border-slate-700/60 bg-[#0d1626]">
            <span className="text-slate-300 font-mono" data-testid="secops-active-path">{active}</span>
            {readonly.has(active) && <span className="text-slate-500">read-only</span>}
            <span className="ml-auto text-slate-500">{dirty.length ? `${dirty.length} unsaved` : 'saved'}</span>
            <button type="button" className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-slate-600 text-slate-200 hover:bg-slate-700/50 disabled:opacity-40" disabled={!dirty.length || busy}
              onClick={() => flush().then((s) => s && toast.success('Saved'))} data-testid="secops-save"><Save size={11} /> Save</button>
          </div>
          <div className="flex-1 min-h-[160px]" data-testid="secops-editor">
            {active ? (
              <CodeEditor key="secops-editor" value={valueOf(active)} language={languageFor(active)} readOnly={readonly.has(active)} docPath={active}
                onChange={(v) => onEdit(active, v)} onSave={() => flush()} fontSize={13} />
            ) : null}
          </div>
          <div className="h-[30%] min-h-[160px] flex flex-col border-t border-slate-700/60 bg-[#070d19]" data-testid="secops-console">
            <div className="flex flex-wrap items-center gap-1.5 px-3 py-1.5 border-b border-slate-800 text-[11px]">
              <TermIcon size={12} className="text-slate-400" /><span className="text-slate-400 mr-1">Console</span>
              {(lab?.toolbar || []).map((b) => (
                <button key={b.command} type="button" disabled={busy} onClick={() => runCommand(b.command)} data-testid={`secops-tool-${b.command.replace(/[^a-z0-9]+/gi, '-')}`}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-slate-600 text-slate-200 hover:bg-slate-700/50 disabled:opacity-40"><Play size={10} className="text-emerald-400" /> {b.label}</button>
              ))}
              <button type="button" className="ml-auto text-slate-500 hover:text-slate-300" onClick={() => runCommand('help')}>help</button>
            </div>
            <div className="flex-1 overflow-y-auto px-3 py-2 font-mono text-[12px] leading-snug" role="log" aria-label="Console output" data-testid="secops-output">
              {(state.console || []).length === 0 && <div className="text-slate-500">Type a command below, or use the buttons above. Try: help</div>}
              {(state.console || []).map((c, i) => (
                <div key={i} className="mb-2">
                  <div className="text-emerald-300">$ {c.cmd}</div>
                  <pre className={`whitespace-pre-wrap break-words ${c.rc === 0 ? 'text-slate-200' : 'text-red-300'}`}>{c.out}</pre>
                </div>
              ))}
              <div ref={consoleEnd} />
            </div>
            <form className="flex items-center gap-2 px-3 py-1.5 border-t border-slate-800" onSubmit={(e) => { e.preventDefault(); runCommand(cmd) }}>
              <span className="text-emerald-400 font-mono text-[12px]">$</span>
              <input aria-label="Console command" data-testid="secops-input" value={cmd} onChange={(e) => setCmd(e.target.value)} autoComplete="off" spellCheck={false}
                placeholder="type a command, for example: help" className="flex-1 bg-transparent outline-none font-mono text-[12px] text-slate-100 placeholder:text-slate-600" />
              <button type="submit" disabled={busy || !cmd.trim()} className="px-2 py-0.5 rounded border border-slate-600 text-[11px] text-slate-200 disabled:opacity-40">Run</button>
            </form>
          </div>
        </div>
        {showTasks && lab ? (
          <SimLabTasksPanel lab={lab} title={lab.title} onCollapse={() => setShowTasks(false)} accent={ACCENT} testPrefix="secops" border="#e5e7eb" ink="#111827" />
        ) : lab ? (
          <button type="button" className="w-7 shrink-0 border-l border-slate-700 text-slate-400 text-[11px]" style={{ writingMode: 'vertical-rl' }} onClick={() => setShowTasks(true)}>Show tasks ({lab.done}/{lab.total})</button>
        ) : null}
      </div>
    </div>
  )
}
