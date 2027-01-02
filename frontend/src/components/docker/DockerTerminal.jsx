import { useEffect, useRef, useState } from 'react'
import { useTerminalKeys } from '../terminal/useTerminalKeys'
import { wordCompleter } from '../terminal/lineEditing'

const BANNER = [
  'Docker host terminal. Type docker commands (docker ps, docker logs <name>, docker run ...), docker compose ..., or host',
  'commands such as ls, cat, chmod, ss -ltn, curl and sleep 10. Commands this lab does not model say so instead of guessing.',
]

const COMMANDS = ['docker', 'compose', 'ps', 'logs', 'run', 'exec', 'inspect', 'images', 'build', 'pull', 'stop', 'start', 'restart', 'rm', 'network', 'volume', 'ls', 'cat', 'chmod', 'curl', 'sleep', 'clear', 'nvidia-smi', 'amd-smi', 'dmesg', 'systemctl', 'journalctl']

/**
 * Typed-command console for graded Docker labs. Every line goes to the engine ("cli" action); the engine answers with the
 * real flags and messages of the command or says it is not available here. Arrow keys walk the history.
 */
export default function DockerTerminal({ lines, onRun, busy, banner = BANNER, prompt = 'labuser@docker-host:/srv/app$ ', testPrefix = 'docker', placeholder = 'docker ps -a' }) {
  const [value, setValue] = useState('')
  const [hist, setHist] = useState([])
  const [cleared, setCleared] = useState(0) // Ctrl+L / clear hide what came before
  const endRef = useRef(null)

  useEffect(() => {
    if (endRef.current?.scrollIntoView) endRef.current.scrollIntoView({ block: 'end' })
  }, [lines])

  const run = async (line) => {
    setHist((h) => [...h, line])
    if (line === 'clear') { setCleared(lines.length); return false }
    return onRun(line) // resolves true when the line opened an editor
  }

  const submit = async (e) => {
    e.preventDefault()
    const line = value.trim()
    if (!line || busy) return
    setValue('')
    await run(line)
  }

  const terminalKeys = useTerminalKeys({
    value,
    setValue,
    history: hist,
    complete: wordCompleter(COMMANDS),
    onClear: () => setCleared(lines.length),
    onLines: async (pasted) => { for (const line of pasted) if ((await run(line.trim())) === true) break },
  })

  return (
    <div className="flex flex-col h-full min-h-[360px] bg-[#0d1117] rounded border border-slate-700 overflow-hidden" data-testid={`${testPrefix}-terminal`}>
      <pre className="flex-1 overflow-auto m-0 p-3 text-[0.75rem] leading-relaxed font-mono text-slate-200 whitespace-pre" data-testid={`${testPrefix}-terminal-output`}>
        {banner.map((b) => <span key={b} className="text-slate-500">{b + '\n'}</span>)}
        {lines.slice(cleared > lines.length ? 0 : cleared).map((l, i) => (
          l.cmd !== undefined
            ? <span key={i}><span className="text-emerald-400">{prompt}</span><span className="text-white">{l.cmd}{'\n'}</span></span>
            : <span key={i} className={l.exit ? 'text-amber-300' : ''}>{l.out ? l.out + '\n' : ''}</span>
        ))}
        <span ref={endRef} />
      </pre>
      <form onSubmit={submit} className="flex items-center gap-2 border-t border-slate-700 px-3 py-2 bg-[#161b22]">
        <span className="font-mono text-[0.75rem] text-emerald-400 shrink-0">$</span>
        <input
          aria-label="Terminal command" data-testid={`${testPrefix}-terminal-input`}
          className="flex-1 bg-transparent outline-none font-mono text-[0.75rem] text-white placeholder-slate-600"
          value={value} onChange={(e) => setValue(e.target.value)} {...terminalKeys}
          placeholder={placeholder} autoComplete="off" spellCheck={false} autoFocus
        />
        <button type="submit" disabled={busy || !value.trim()} className="docker-btn-primary px-3 py-1 text-xs">Run</button>
      </form>
    </div>
  )
}
