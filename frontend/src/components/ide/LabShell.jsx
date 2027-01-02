/**
 * The integrated terminal of a lab console. It only sends lines to the lab backend and prints what comes back, so whatever a
 * command changes is the same state the editor and the console show.
 */
import { useEffect, useRef, useState } from 'react'
import { capLines } from '../../utils/capLines'
import { mouseOnly } from '../../utils/a11y'
import { useTerminalKeys } from '../terminal/useTerminalKeys'

const ANSI = /\x1b\[[0-9;]*[mJ]/g

export default function LabShell({ run, prompt = '$', intro = '', testPrefix = 'lab' }) {
  const [lines, setLines] = useState(() => (intro ? [{ kind: 'info', text: intro }] : []))
  const [cmd, setCmd] = useState('')
  const [history, setHistory] = useState([])
  const [working, setWorking] = useState(false)
  const endRef = useRef(null)
  const inputRef = useRef(null)
  // A pasted block runs after several renders: each line needs the props of the render it starts in.
  const runRef = useRef(run)
  runRef.current = run
  const promptRef = useRef(prompt)
  promptRef.current = prompt
  const queue = useRef([])
  const draining = useRef(false)
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'nearest' }) }, [lines])

  const add = (more) => setLines((l) => capLines([...l, ...more]))

  const runOne = async (line) => {
    add([{ kind: 'cmd', text: `${promptRef.current} ${line}` }])
    setHistory((h) => [...h, line])
    try {
      const res = await runRef.current(line)
      if (!res) add([{ kind: 'err', text: 'The lab is busy: run the command again.' }])
      else if (res.ok === false) add([{ kind: 'err', text: res.error || 'The command could not run.' }])
      else if (res.lines?.some((x) => x.includes('\x1b[2J'))) setLines([])
      else add((res.lines || []).map((text) => ({ kind: res.rc ? 'err' : 'out', text: text.replace(ANSI, '') })))
    } catch (e) {
      add([{ kind: 'err', text: e?.response?.data?.error || 'The terminal could not reach the lab server.' }])
    }
  }

  const submit = async (entered) => {
    queue.current.push(...entered.map((l) => l.trim()).filter(Boolean))
    if (draining.current || !queue.current.length) return
    draining.current = true
    setWorking(true)
    while (queue.current.length) {
      await runOne(queue.current.shift())
      await new Promise((done) => setTimeout(done, 0)) // let the console finish its render
    }
    draining.current = false
    setWorking(false)
  }

  const keys = useTerminalKeys({
    value: cmd,
    setValue: setCmd,
    history,
    onCancel: (line) => { queue.current = []; add([{ kind: 'cmd', text: `${promptRef.current} ${line}^C` }]) },
    onClear: () => setLines([]),
    onLines: submit,
  })

  const onKeyDown = (e) => {
    if (keys.onKeyDown(e)) return
    if (e.key !== 'Enter') return
    e.preventDefault()
    if (working) return
    setCmd('')
    submit([cmd])
  }

  return (
    <div className="h-full overflow-auto bg-[#0d1117] p-2 font-mono text-[0.75rem] leading-5 text-slate-200" data-testid={`${testPrefix}-shell`} {...mouseOnly(() => inputRef.current?.focus())}>
      <div role="log" aria-live="polite" data-testid={`${testPrefix}-shell-output`}>
        {lines.map((l, i) => (
          <div key={i} className={`whitespace-pre-wrap break-words ${l.kind === 'cmd' ? 'font-semibold text-white' : l.kind === 'err' ? 'text-red-400' : l.kind === 'info' ? 'text-slate-400' : ''}`}>
            {l.text}
          </div>
        ))}
      </div>
      <div className="flex items-center gap-2">
        <span className="whitespace-nowrap text-emerald-400">{prompt}</span>
        <input ref={inputRef} className="min-w-0 flex-1 bg-transparent text-slate-100 outline-none" value={cmd} onChange={(e) => setCmd(e.target.value)} onKeyDown={onKeyDown} onPaste={keys.onPaste}
          readOnly={working} autoComplete="off" spellCheck={false} aria-label="Terminal command" data-testid={`${testPrefix}-shell-input`} />
        {working && <span className="text-slate-500">running…</span>}
      </div>
      <div ref={endRef} />
    </div>
  )
}
