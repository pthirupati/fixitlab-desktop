import { useCallback, useEffect, useRef, useState } from 'react'
import { Loader2, Play, Trash2, Info } from 'lucide-react'
import { labApi } from '../../api/labs'
import { dialectInfo } from '../../utils/ide/sqlRunFormat'
import SqlResults from './SqlResults'

/**
 * Interactive SQL console for a SQL lab (mysql> / lab=# / sqlite> prompt).
 *
 * The server keeps no connection between calls: every command is replayed on a fresh in-memory copy of the lab database
 * (read-only fixture, optionally your solution.sql, then the console statements that succeeded earlier), so the console behaves like
 * one continuing session without any state living on the server. Console changes never touch your script or the grader.
 */
export default function SqlConsole({ sessionId, dialect = 'sqlite', files, entrypoint, disabled = false, injectedCommand, onInjectedHandled, onRan }) {
  const info = dialectInfo(dialect)
  const [input, setInput] = useState('')
  const [transcript, setTranscript] = useState([])   // statements shown, in order
  const [replay, setReplay] = useState([])           // successful statements to replay before each new command
  const [history, setHistory] = useState([])
  const [histIdx, setHistIdx] = useState(-1)
  const [busy, setBusy] = useState(false)
  const [useSolution, setUseSolution] = useState(false)
  const [view, setView] = useState('text')
  const [error, setError] = useState('')
  const endRef = useRef(null)
  const taRef = useRef(null)
  const seq = useRef(0)

  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [transcript, busy])

  const run = useCallback(async (text) => {
    const cmd = (text ?? input).trim()
    if (!cmd || busy || disabled) return
    setBusy(true)
    setError('')
    try {
      const res = await labApi.codeRun(sessionId, {
        language: 'sql', files, entrypoint, console: cmd, include_solution: useSolution, console_replay: replay.join('\n'),
      })
      const stmts = (res.statements || []).map((s) => ({ ...s, n: ++seq.current }))
      if (!stmts.length && res.error) setError(res.error)
      setTranscript((t) => [...t, ...stmts].slice(-200))
      // Remember commands that ran cleanly so the next command sees their effect (the server replays them).
      if (stmts.length && !stmts.some((x) => x.error)) setReplay((r) => [...r, cmd.endsWith(';') || cmd.startsWith('\\') ? cmd : `${cmd};`].slice(-60))
      setHistory((h) => [cmd, ...h.filter((x) => x !== cmd)].slice(0, 50))
      setHistIdx(-1)
      setInput('')
      if (onRan) onRan(res)
    } catch (e) {
      setError(e?.response?.data?.error || e?.message || 'The console request failed')
    } finally {
      setBusy(false)
    }
  }, [input, busy, disabled, sessionId, files, entrypoint, useSolution, replay, onRan])

  useEffect(() => {
    if (injectedCommand) {
      setInput(injectedCommand)
      run(injectedCommand)
      if (onInjectedHandled) onInjectedHandled()
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps -- run once per injected command
  }, [injectedCommand])

  const onKeyDown = (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); run() }
    else if (e.key === 'ArrowUp' && !input.includes('\n') && history.length) {
      e.preventDefault()
      const i = Math.min(histIdx + 1, history.length - 1)
      setHistIdx(i); setInput(history[i])
    } else if (e.key === 'ArrowDown' && histIdx >= 0 && !input.includes('\n')) {
      e.preventDefault()
      const i = histIdx - 1
      setHistIdx(i); setInput(i < 0 ? '' : history[i])
    }
  }

  return (
    <div className="flex flex-col h-full min-h-0" data-testid="sql-console">
      <div className="flex flex-wrap items-center gap-2 pb-1.5 text-2xs text-[var(--vsc-muted)]">
        <span className="inline-flex items-center gap-1" title="Each command runs on a fresh in-memory copy of the lab database; commands that worked are replayed first, so the session continues. Nothing you do here changes your script or the grader.">
          <Info size={11} /> {info.tagline}: session replayed per command
        </span>
        <label className="inline-flex items-center gap-1 cursor-pointer ml-auto">
          <input type="checkbox" checked={useSolution} onChange={(e) => { setUseSolution(e.target.checked); setReplay([]); setTranscript([]) }} />
          after my solution.sql
        </label>
        <button type="button" className="vsc-btn" onClick={() => setView((v) => (v === 'text' ? 'grid' : 'text'))} title="Switch between client text layout and result grid">{view === 'text' ? 'Grid view' : 'Text view'}</button>
        <button type="button" className="vsc-btn" onClick={() => { setTranscript([]); setReplay([]); setError('') }} title="Clear the console and start a new session"><Trash2 size={11} /> Reset session</button>
      </div>
      <div className="flex-1 min-h-0 overflow-auto rounded border border-white/10 bg-black/20 p-2">
        {transcript.length === 0 && !error && (
          <p className="m-0 text-[var(--vsc-muted)] font-mono text-[0.75rem]">
            {dialect === 'mysql' ? "Try: SHOW PROCESSLIST;  SHOW VARIABLES LIKE 'max_conn%';  SHOW REPLICA STATUS\\G  (also \\! tail -n 20 /var/log/mysql/error.log)" : dialect === 'postgresql' ? "Try: \\dt   SELECT * FROM pg_stat_activity;   SHOW max_connections;   \\! tail -n 20 /var/log/postgresql/postgresql-16-main.log" : "Try: SELECT name FROM sqlite_master;   PRAGMA journal_mode;"}
          </p>
        )}
        <SqlResults statements={transcript} dialect={dialect} view={view} />
        {error && <p className="m-0 mt-2 text-red-300 font-mono text-[0.75rem]" role="alert">{error}</p>}
        <div ref={endRef} />
      </div>
      <div className="flex gap-2 pt-1.5 items-start">
        <span className="font-mono text-[0.75rem] text-cyan-300 pt-1.5 whitespace-nowrap">{info.prompt.trim()}</span>
        <textarea
          ref={taRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          disabled={disabled}
          spellCheck={false}
          aria-label="SQL console input"
          placeholder="Type a statement; Ctrl/Cmd+Enter runs it. Up arrow recalls history."
          className="flex-1 font-mono text-[0.75rem] rounded border border-white/15 bg-black/30 text-[var(--vsc-text)] px-2 py-1 resize-y min-h-[44px]"
        />
        <button type="button" className="vsc-btn vsc-btn-primary min-h-[44px]" onClick={() => run()} disabled={busy || disabled || !input.trim()} aria-label="Run console command">
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Play size={13} />} Run
        </button>
      </div>
    </div>
  )
}
