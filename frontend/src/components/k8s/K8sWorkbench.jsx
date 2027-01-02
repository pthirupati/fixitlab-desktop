import { useCommandEditor } from '../editor/useCommandEditor'
import { useEffect, useRef, useState } from 'react'
import { Terminal, FileCode, Play, Save, Download, FilePlus } from 'lucide-react'
import toast from 'react-hot-toast'
import { k8sApi } from '../../api/k8s'
import { useTerminalKeys } from '../terminal/useTerminalKeys'
import { wordCompleter } from '../terminal/lineEditing'

export const KINDS = ['Deployment', 'StatefulSet', 'DaemonSet', 'Job', 'CronJob', 'HorizontalPodAutoscaler', 'Service', 'Endpoints', 'ConfigMap', 'Secret',
  'Ingress', 'NetworkPolicy', 'PersistentVolumeClaim', 'Role', 'RoleBinding', 'ServiceAccount', 'ResourceQuota', 'LimitRange', 'PodDisruptionBudget',
  'Pod', 'Node', 'StorageClass']

/** True while a heredoc (`<<EOF`) is open: Enter must add a line instead of running the command. */
export function heredocOpen(text) {
  const first = text.split('\n')[0]
  const m = first.match(/<<-?\s*['"]?([A-Za-z_][A-Za-z0-9_]*)['"]?/)
  if (!m) return false
  const rest = text.split('\n').slice(1)
  return !rest.some((l) => l.trim() === m[1])
}

/** kubectl terminal for a graded lab: every line runs against the same cluster the grader reads. */
export function K8sKubectlTerminal({ sessionId, onAfter }) {
  const [lines, setLines] = useState([{ kind: 'out', text: 'Lab terminal. kubectl, ssh <node> <command> and ls/cat for manifest files. Type help for the list.' }])
  const [input, setInput] = useState('')
  const [history, setHistory] = useState([])
  const [busy, setBusy] = useState(false)
  const endRef = useRef(null)
  const editor = useCommandEditor({
    // a manifest being edited is only held until the editor exits; a file is saved as it is written
    save: (file, content) => (file.apply === 'manifest' ? { ok: true } : k8sApi.saveManifest(sessionId, file.path, content)),
    apply: (_file, content) => k8sApi.applyManifest(sessionId, content),
    onClose: (done) => {
      if (done) setLines((ls) => [...ls, ...done.split('\n').map((text) => ({ kind: 'out', text }))])
      onAfter?.()
    },
  })

  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [lines])

  const submit = async () => {
    const text = input.replace(/\s+$/, '')
    if (!text.trim() || busy) return
    setBusy(true)
    setHistory((h) => [...h, text])
    setInput('')
    const echoed = text.split('\n')
    setLines((ls) => [...ls, ...echoed.map((l, i) => ({ kind: 'cmd', text: (i === 0 ? '$ ' : '> ') + l }))])
    try {
      if (text.trim() === 'clear') {
        setLines([])
      } else {
        const res = await k8sApi.kubectl(sessionId, text)
        if (res?.editor) editor.open(res.editor)
        const out = res?.output ?? ''
        setLines((ls) => [...ls, ...(out ? out.split('\n').map((l) => ({ kind: res.exit_code ? 'err' : 'out', text: l })) : [])])
        onAfter?.()
      }
    } catch (e) {
      setLines((ls) => [...ls, { kind: 'err', text: e?.response?.data?.error || 'The lab terminal could not run that command' }])
    } finally {
      setBusy(false)
    }
  }

  const terminalKeys = useTerminalKeys({
    value: input,
    setValue: setInput,
    history,
    complete: wordCompleter(['kubectl', 'get', 'describe', 'logs', 'apply', 'delete', 'edit', 'exec', 'rollout', 'scale', 'create', 'explain', 'top', 'pods', 'deployments', 'services', 'nodes', 'events', 'namespaces', 'configmaps', 'secrets', 'ingress', 'clear']),
    onList: (found) => setLines((ls) => [...ls, { kind: 'out', text: found.join('  ') }]),
    onCancel: (typed) => setLines((ls) => [...ls, { kind: 'cmd', text: `$ ${typed}^C` }]),
    onClear: () => setLines([]),
  })

  const onKeyDown = (e) => {
    if (terminalKeys.onKeyDown(e)) return
    if (e.key === 'Enter' && !e.shiftKey) {
      if (heredocOpen(input)) return // let the newline through
      e.preventDefault()
      submit()
    }
  }

  return (
    <div className="h-full flex flex-col bg-[#0f1720] text-slate-100 font-mono text-[0.75rem]" data-testid="k8s-terminal">
      {editor.overlay}
      <div className="flex-1 overflow-auto px-3 py-2 whitespace-pre" data-testid="k8s-terminal-output">
        {lines.map((l, i) => (
          <div key={i} className={l.kind === 'cmd' ? 'text-emerald-300' : l.kind === 'err' ? 'text-rose-300' : 'text-slate-200'}>{l.text || ' '}</div>
        ))}
        <div ref={endRef} />
      </div>
      <div className="border-t border-slate-700 flex items-start gap-2 px-3 py-2">
        <span className="text-emerald-300 pt-0.5">$</span>
        <textarea
          data-testid="k8s-terminal-input"
          aria-label="kubectl command"
          className="flex-1 bg-transparent outline-none resize-none text-slate-100 placeholder-slate-500"
          rows={Math.min(6, Math.max(1, input.split('\n').length))}
          value={input}
          disabled={busy}
          placeholder="kubectl get pods -A"
          spellCheck={false}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
        />
      </div>
    </div>
  )
}

/** Edit a manifest (a saved file or a live object), save it, and `kubectl apply` it. */
export function K8sManifestEditor({ sessionId, files = [], onAfter, defaultNs = 'shop' }) {
  const [name, setName] = useState('manifest.yaml')
  const [text, setText] = useState('')
  const [kind, setKind] = useState('Deployment')
  const [objName, setObjName] = useState('')
  const [objNs, setObjNs] = useState(defaultNs)
  useEffect(() => { setObjNs(defaultNs) }, [defaultNs])
  const [output, setOutput] = useState('')
  const [busy, setBusy] = useState(false)

  const openFile = async (f) => {
    const res = await k8sApi.readManifest(sessionId, f).catch(() => null)
    if (res?.ok) { setName(f); setText(res.text) } else toast.error(res?.error || 'Could not open the file')
  }
  const loadLive = async () => {
    if (!objName.trim()) { toast.error('Enter the object name'); return }
    setBusy(true)
    try {
      const res = await k8sApi.getManifest(sessionId, kind, objName.trim(), ['Node', 'StorageClass'].includes(kind) ? '' : objNs.trim())
      if (res?.ok) { setText(res.text); setName(`${objName.trim()}.yaml`); setOutput('') } else toast.error(res?.error || 'Not found')
    } catch (e) {
      toast.error(e?.response?.data?.error || 'Not found')
    } finally { setBusy(false) }
  }
  const save = async () => {
    setBusy(true)
    try {
      const res = await k8sApi.saveManifest(sessionId, name.trim(), text)
      if (res?.ok) { toast.success(`Saved ${name}`); onAfter?.() } else toast.error(res?.error || 'Could not save')
    } catch (e) {
      toast.error(e?.response?.data?.error || 'Could not save')
    } finally { setBusy(false) }
  }
  const apply = async () => {
    setBusy(true)
    try {
      const res = await k8sApi.applyManifest(sessionId, text)
      setOutput(res?.output || res?.message || '')
      onAfter?.()
    } catch (e) {
      setOutput(e?.response?.data?.error || e?.response?.data?.output || 'kubectl apply failed')
      onAfter?.()
    } finally { setBusy(false) }
  }

  return (
    <div className="h-full flex min-h-0 bg-white text-slate-900 text-sm" data-testid="k8s-manifest-editor">
      <div className="w-[190px] shrink-0 border-r border-slate-200 p-2 overflow-auto space-y-3">
        <div>
          <div className="text-2xs uppercase tracking-wide text-slate-500 mb-1">Files</div>
          {files.length === 0 && <div className="text-xs text-slate-500">No files yet</div>}
          {files.map((f) => (
            <button key={f} type="button" onClick={() => openFile(f)} className="block w-full text-left text-xs px-2 py-1 rounded hover:bg-slate-100">
              <FileCode size={12} className="inline mr-1" />{f}
            </button>
          ))}
          <button type="button" className="k8s-btn-ghost mt-1" onClick={() => { setName('new.yaml'); setText(''); setOutput('') }}>
            <FilePlus size={12} className="inline mr-1" />New file
          </button>
        </div>
        <div>
          <div className="text-2xs uppercase tracking-wide text-slate-500 mb-1">Load a live object</div>
          <select aria-label="Kind" className="w-full border border-slate-300 bg-white text-slate-900 rounded px-1 py-1 text-xs mb-1" value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map((k) => <option key={k}>{k}</option>)}
          </select>
          <input aria-label="Object name" className="w-full border border-slate-300 bg-white text-slate-900 rounded px-1 py-1 text-xs mb-1" placeholder="name" value={objName} onChange={(e) => setObjName(e.target.value)} />
          <input aria-label="Namespace" className="w-full border border-slate-300 bg-white text-slate-900 rounded px-1 py-1 text-xs mb-1" placeholder="namespace" value={objNs} onChange={(e) => setObjNs(e.target.value)} />
          <button type="button" className="k8s-btn-ghost" disabled={busy} onClick={loadLive}><Download size={12} className="inline mr-1" />Load YAML</button>
        </div>
      </div>
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="flex items-center gap-2 px-3 py-1.5 border-b border-slate-200">
          <input aria-label="File name" className="border border-slate-300 bg-white text-slate-900 rounded px-2 py-1 text-xs w-48" value={name} onChange={(e) => setName(e.target.value)} />
          <button type="button" className="k8s-btn-ghost" disabled={busy || !text.trim()} onClick={save}><Save size={12} className="inline mr-1" />Save</button>
          <button type="button" className="k8s-btn-primary px-3 py-1 text-xs" disabled={busy || !text.trim()} onClick={apply} data-testid="k8s-manifest-apply">
            <Play size={12} className="inline mr-1" />kubectl apply
          </button>
        </div>
        <textarea
          data-testid="k8s-manifest-text"
          aria-label="Manifest YAML"
          className="flex-1 min-h-0 font-mono text-[0.75rem] p-3 outline-none resize-none bg-white text-slate-900"
          spellCheck={false}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={'apiVersion: apps/v1\nkind: Deployment\n...'}
        />
        {output && <pre className="max-h-[110px] overflow-auto bg-slate-900 text-slate-100 text-[0.75rem] px-3 py-2 whitespace-pre-wrap" data-testid="k8s-manifest-output">{output}</pre>}
      </div>
    </div>
  )
}

export { Terminal as K8sTerminalIcon }
