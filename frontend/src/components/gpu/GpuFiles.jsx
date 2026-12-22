import { useEffect, useState } from 'react'

/** Editor for the node's configuration files (unit files, env files, manifests, daemon.json, model configs ...).
 *  Saving writes the file into the modelled node; commands read it from there (systemd units still need daemon-reload). */
export default function GpuFiles({ files, onSave, busy }) {
  const names = Object.keys(files || {})
  const [current, setCurrent] = useState(names[0] || '')
  const [text, setText] = useState(files?.[names[0]]?.content ?? '')
  const [dirty, setDirty] = useState(false)

  useEffect(() => {
    if (!dirty) setText(files?.[current]?.content ?? '')
  }, [files, current, dirty])

  const open = (name) => { setCurrent(name); setText(files?.[name]?.content ?? ''); setDirty(false) }
  const save = async () => { const r = await onSave(current, text); if (r !== false) setDirty(false) }

  return (
    <div className="grid md:grid-cols-[300px_1fr] gap-3 h-full min-h-[60vh]" data-testid="gpu-files">
      <div className="bg-white border border-slate-200 rounded p-2 overflow-auto max-h-[70vh]">
        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Node files ({names.length})</h4>
        <ul className="space-y-0.5">
          {names.map((n) => (
            <li key={n}>
              <button type="button" onClick={() => open(n)} data-testid={`gpu-file-${n}`} title={`${n}  ${files[n].mode}  ${files[n].owner}`}
                className={`w-full text-left text-[11px] font-mono px-2 py-1 rounded break-all ${n === current ? 'bg-emerald-100 text-emerald-900' : 'hover:bg-slate-100 text-slate-700'}`}>
                {n}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-col bg-white border border-slate-200 rounded overflow-hidden">
        <div className="flex items-center justify-between px-3 py-2 border-b border-slate-200 bg-slate-50">
          <span className="text-xs font-mono text-slate-700">{current || 'No file selected'}{dirty ? ' (unsaved)' : ''}
            {current && files?.[current] ? <span className="text-slate-400 ml-2">{files[current].mode} {files[current].owner}</span> : null}</span>
          <button type="button" className="px-3 py-1 text-xs rounded bg-emerald-700 text-white disabled:opacity-40" disabled={busy || !current || !dirty} onClick={save} data-testid="gpu-file-save">Save</button>
        </div>
        <textarea aria-label={`Edit ${current}`} data-testid="gpu-file-editor" className="flex-1 min-h-[50vh] p-3 font-mono text-[12px] leading-relaxed outline-none resize-none bg-white text-slate-900"
          value={text} spellCheck={false} disabled={!current}
          onChange={(e) => { setText(e.target.value); setDirty(true) }} />
      </div>
    </div>
  )
}
