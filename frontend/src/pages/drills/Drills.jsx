import { useEffect, useState } from 'react'
import { drillApi } from '../../api/drills'
import { PageHeader } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'

/** One drill at a time from the spaced schedule, answered at a prompt that runs in the lab shell. */
export default function Drills() {
  usePageTitle('Command drills')
  const [queue, setQueue] = useState(null)
  const [failed, setFailed] = useState(false)
  const [done, setDone] = useState([]) // drills finished or skipped in this visit
  const [lines, setLines] = useState([])
  const [outputs, setOutputs] = useState([])
  const [line, setLine] = useState('')
  const [passed, setPassed] = useState(false)
  const [answer, setAnswer] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => {
    setFailed(false)
    drillApi.queue().then(setQueue).catch(() => setFailed(true))
  }
  useEffect(load, [])

  const drill = queue?.ready.find((d) => !done.includes(d.id))

  const next = () => {
    setDone((ids) => [...ids, drill.id])
    setLines([]); setOutputs([]); setLine(''); setPassed(false); setAnswer(''); setFailed(false)
  }

  const send = async (event) => {
    event.preventDefault()
    if (!line.trim() || busy) return
    setBusy(true)
    setFailed(false)
    try {
      // The host is rebuilt for each attempt, so every line typed so far is sent again.
      const typed = [...lines, line]
      const result = await drillApi.attempt(drill.id, typed)
      setLines(typed); setOutputs(result.outputs); setPassed(result.passed); setLine('')
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  const reveal = async () => {
    try { setAnswer((await drillApi.reveal(drill.id)).answer) } catch { setFailed(true) }
  }

  return (
    <div className="max-w-3xl mx-auto animate-fade-in">
      <PageHeader eyebrow="Practice" title="Command drills"
        subtitle={queue ? `${queue.learned} of ${queue.total} learned` : 'Short command-line exercises that come back before you forget them.'} />

      {failed && (
        <p role="alert" className="text-sm text-amber-300">
          That did not reach the drill shell.{' '}
          {!queue && <button type="button" className="underline" onClick={load}>Retry</button>}
        </p>
      )}
      {!queue && !failed && <p role="status" className="text-sm text-surface-400">Loading drills…</p>}

      {queue && !drill && (
        <p role="status" className="glass-card p-5 text-sm text-surface-300">
          Nothing more is due now.{queue.next_due && ` The next drill comes back on ${new Date(queue.next_due).toLocaleString()}.`}
        </p>
      )}

      {drill && (
        <section className="glass-card p-5 space-y-3" aria-label={`Drill: ${drill.topic}`}>
          <p className="text-[11px] uppercase tracking-widest text-surface-500 m-0">
            {drill.topic} · {drill.seen ? 'review' : 'new'}
          </p>
          <p className="text-sm text-white m-0">{drill.task}</p>
          <div className="rounded-lg bg-black/60 p-3 font-mono text-xs text-surface-200 space-y-1" aria-live="polite">
            {lines.map((typed, i) => (
              <div key={i}>
                <div className="text-accent-green">$ {typed}</div>
                {outputs[i] && <pre className="m-0 whitespace-pre-wrap">{outputs[i]}</pre>}
              </div>
            ))}
            {!passed && (
              <form onSubmit={send} className="flex items-center gap-2">
                <span aria-hidden="true" className="text-accent-green">$</span>
                <input aria-label="Command" value={line} onChange={(e) => setLine(e.target.value)} autoFocus
                  spellCheck="false" autoCapitalize="off" autoComplete="off"
                  className="flex-1 bg-transparent outline-none border-0 text-surface-100 font-mono text-xs" />
              </form>
            )}
          </div>
          {passed && <p role="status" className="text-sm text-accent-green m-0">Done. The host is in the state the task asks for.</p>}
          {answer && <p className="text-sm text-surface-300 m-0">One way: <code className="text-accent-cyan">{answer}</code></p>}
          <div className="flex gap-2">
            {!passed && !answer && <button type="button" className="btn-secondary text-xs" onClick={reveal}>Show answer</button>}
            {!passed && lines.length > 0 && (
              <button type="button" className="btn-secondary text-xs" onClick={() => { setLines([]); setOutputs([]) }}>Start over</button>
            )}
            <button type="button" className="btn-primary text-xs" onClick={next}>{passed || answer ? 'Next drill' : 'Skip'}</button>
          </div>
        </section>
      )}
    </div>
  )
}
