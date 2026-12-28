import { useEffect, useRef, useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { FixitPanel } from '../design'

/**
 * Line-based terminal of one lesson machine. `draft` lets the lesson text put a command on the input line;
 * the learner still presses Enter to run it.
 */
export default function LessonTerminal({ prompt, transcript, busy, draft, onRun, onReset }) {
  const [input, setInput] = useState('')
  const [cursor, setCursor] = useState(null) // position in history while pressing up/down
  const inputRef = useRef(null)
  const logRef = useRef(null)

  useEffect(() => {
    if (!draft) return
    setInput(draft.command)
    inputRef.current?.focus()
  }, [draft])

  useEffect(() => {
    const log = logRef.current
    if (log) log.scrollTop = log.scrollHeight
  }, [transcript])

  const submit = async (event) => {
    event.preventDefault()
    const command = input.trim()
    if (!command || busy) return
    setInput('')
    setCursor(null)
    const ok = await onRun(command)
    if (!ok) setInput(command)
  }

  const recall = (event) => {
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
    event.preventDefault()
    const last = transcript.length
    const from = cursor ?? last
    const next = Math.max(0, Math.min(last, from + (event.key === 'ArrowUp' ? -1 : 1)))
    setCursor(next)
    setInput(transcript[next]?.cmd || '')
  }

  return (
    <FixitPanel padding="p-0" className="overflow-hidden">
      <div className="flex items-center justify-between px-4 py-2 border-b border-surface-800">
        <h2 className="text-sm font-semibold text-white">Your machine</h2>
        <button type="button" onClick={onReset} disabled={busy} className="text-xs text-surface-400 hover:text-accent-cyan inline-flex items-center gap-1">
          <RotateCcw size={12} /> Reset lesson
        </button>
      </div>
      {/* Focusable so keyboard users can scroll long output. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <pre ref={logRef} role="log" aria-label="Terminal output" tabIndex={0} className="h-[360px] lg:h-[60vh] overflow-auto p-4 bg-surface-950/80 text-[13px] font-mono text-surface-200 whitespace-pre-wrap">
        {transcript.map((entry, index) => (
          <span key={index}>
            <span className="text-accent-cyan">{entry.prompt}</span>{entry.cmd}{'\n'}
            {entry.output ? `${entry.output}\n` : ''}
          </span>
        ))}
      </pre>
      <form onSubmit={submit} className="flex items-center gap-2 px-4 py-2 border-t border-surface-800 bg-surface-950">
        <span className="text-xs font-mono text-accent-cyan shrink-0" aria-hidden="true">{prompt}</span>
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => { setInput(e.target.value); setCursor(null) }}
          onKeyDown={recall}
          aria-label="Command"
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          maxLength={1000}
          className="flex-1 min-w-0 bg-transparent text-surface-100 font-mono text-sm border-0 outline-none"
          placeholder="type a command and press Enter"
        />
        <button type="submit" disabled={busy} className="btn-secondary text-xs disabled:opacity-60">{busy ? 'Running…' : 'Run'}</button>
      </form>
    </FixitPanel>
  )
}
