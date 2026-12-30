/**
 * The integrated terminal of a lab console. It only sends lines to the lab backend and prints what comes back, so whatever a
 * command changes is the same state the editor and the console show.
 */
import { useEffect, useRef, useState } from 'react'
import { capLines } from '../../utils/capLines'
import { mouseOnly } from '../../utils/a11y'

const ANSI = /\x1b\[[0-9;]*[mJ]/g

export default function LabShell({ run, prompt = '$', intro = '', testPrefix = 'lab' }) {
  const [lines, setLines] = useState(() => (intro ? [{ kind: 'info', text: intro }] : []))
  const [cmd, setCmd] = useState('')
  const [history, setHistory] = useState([])
  const [at, setAt] = useState(-1)
  const [working, setWorking] = useState(false)
  const endRef = useRef(null)
  const inputRef = useRef(null)
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'nearest' }) }, [lines])

  const add = (more) => setLines((l) => capLines([...l, ...more]))

  const submit = async () => {
    const line = cmd.trim()
    if (!line || working) return
    add([{ kind: 'cmd', text: `${prompt} ${line}` }])
    setHistory((h) => [...h, line])
    setAt(-1)
    setCmd('')
    setWorking(true)
    try {
      const res = await run(line)
      if (!res) add([{ kind: 'err', text: 'The lab is busy: run the command again.' }])
      else if (res.ok === false) add([{ kind: 'err', text: res.error || 'The command could not run.' }])
      else if (res.lines?.some((x) => x.includes('\x1b[2J'))) setLines([])
      else add((res.lines || []).map((text) => ({ kind: res.rc ? 'err' : 'out', text: text.replace(ANSI, '') })))
    } catch (e) {
      add([{ kind: 'err', text: e?.response?.data?.error || 'The terminal could not reach the lab server.' }])
    } finally {
      setWorking(false)
    }
  }

  const onKey = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      submit()
    } else if (e.key === 'ArrowUp' && history.length) {
      e.preventDefault()
      const i = at < 0 ? history.length - 1 : Math.max(0, at - 1)
      setAt(i)
      setCmd(history[i])
    } else if (e.key === 'ArrowDown' && at >= 0) {
      e.preventDefault()
      const i = at + 1
      setAt(i >= history.length ? -1 : i)
      setCmd(i >= history.length ? '' : history[i])
    }
  }

  return (
    <div className="h-full overflow-auto bg-[#0d1117] p-2 font-mono text-[12px] leading-5 text-slate-200" data-testid={`${testPrefix}-shell`} {...mouseOnly(() => inputRef.current?.focus())}>
      <div role="log" aria-live="polite" data-testid={`${testPrefix}-shell-output`}>
        {lines.map((l, i) => (
          <div key={i} className={`whitespace-pre-wrap break-words ${l.kind === 'cmd' ? 'font-semibold text-white' : l.kind === 'err' ? 'text-red-400' : l.kind === 'info' ? 'text-slate-400' : ''}`}>
            {l.text}
          </div>
        ))}
      </div>
      <div className="flex items-center gap-2">
        <span className="whitespace-nowrap text-emerald-400">{prompt}</span>
        <input ref={inputRef} className="min-w-0 flex-1 bg-transparent text-slate-100 outline-none" value={cmd} onChange={(e) => setCmd(e.target.value)} onKeyDown={onKey}
          readOnly={working} autoComplete="off" spellCheck={false} aria-label="Terminal command" data-testid={`${testPrefix}-shell-input`} />
        {working && <span className="text-slate-500">running…</span>}
      </div>
      <div ref={endRef} />
    </div>
  )
}
