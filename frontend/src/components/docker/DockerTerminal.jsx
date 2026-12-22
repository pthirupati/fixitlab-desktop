import { useEffect, useRef, useState } from 'react'

const BANNER = [
  'Docker host terminal. Type docker commands (docker ps, docker logs <name>, docker run ...), docker compose ..., or host',
  'commands such as ls, cat, chmod, ss -ltn, curl and sleep 10. Commands this lab does not model say so instead of guessing.',
]

/**
 * Typed-command console for graded Docker labs. Every line goes to the engine ("cli" action); the engine answers with the
 * real flags and messages of the command or says it is not available here. Arrow keys walk the history.
 */
export default function DockerTerminal({ lines, onRun, busy, banner = BANNER, prompt = 'labuser@docker-host:/srv/app$ ', testPrefix = 'docker', placeholder = 'docker ps -a' }) {
  const [value, setValue] = useState('')
  const [hist, setHist] = useState([])
  const [pos, setPos] = useState(-1)
  const endRef = useRef(null)

  useEffect(() => {
    if (endRef.current?.scrollIntoView) endRef.current.scrollIntoView({ block: 'end' })
  }, [lines])

  const submit = async (e) => {
    e.preventDefault()
    const line = value.trim()
    if (!line || busy) return
    setHist((h) => [...h, line])
    setPos(-1)
    setValue('')
    await onRun(line)
  }

  const onKeyDown = (e) => {
    if (e.key === 'ArrowUp' && hist.length) {
      e.preventDefault()
      const next = pos === -1 ? hist.length - 1 : Math.max(0, pos - 1)
      setPos(next)
      setValue(hist[next])
    } else if (e.key === 'ArrowDown' && pos !== -1) {
      e.preventDefault()
      const next = pos + 1
      if (next >= hist.length) { setPos(-1); setValue('') } else { setPos(next); setValue(hist[next]) }
    }
  }

  return (
    <div className="flex flex-col h-full min-h-[360px] bg-[#0d1117] rounded border border-slate-700 overflow-hidden" data-testid={`${testPrefix}-terminal`}>
      <pre className="flex-1 overflow-auto m-0 p-3 text-[12px] leading-relaxed font-mono text-slate-200 whitespace-pre" data-testid={`${testPrefix}-terminal-output`}>
        {banner.map((b) => <span key={b} className="text-slate-500">{b + '\n'}</span>)}
        {lines.map((l, i) => (
          l.cmd !== undefined
            ? <span key={i}><span className="text-emerald-400">{prompt}</span><span className="text-white">{l.cmd}{'\n'}</span></span>
            : <span key={i} className={l.exit ? 'text-amber-300' : ''}>{l.out ? l.out + '\n' : ''}</span>
        ))}
        <span ref={endRef} />
      </pre>
      <form onSubmit={submit} className="flex items-center gap-2 border-t border-slate-700 px-3 py-2 bg-[#161b22]">
        <span className="font-mono text-[12px] text-emerald-400 shrink-0">$</span>
        <input
          aria-label="Terminal command" data-testid={`${testPrefix}-terminal-input`}
          className="flex-1 bg-transparent outline-none font-mono text-[12px] text-white placeholder-slate-600"
          value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={onKeyDown}
          placeholder={placeholder} autoComplete="off" spellCheck={false} autoFocus
        />
        <button type="submit" disabled={busy || !value.trim()} className="docker-btn-primary px-3 py-1 text-xs">Run</button>
      </form>
    </div>
  )
}
