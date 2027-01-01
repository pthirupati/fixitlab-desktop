import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { desktopApi, errMsg } from '../api'
import { usePageTitle } from '../../hooks/usePageTitle'

/**
 * A real Linux (Alpine) in an emulator, from the optional "linux" component. It runs in a worker only while this
 * page is open: Stop, or leaving the page, ends the worker and frees its memory.
 */
export default function RealLinux() {
  usePageTitle('Real Linux', 'An interactive Linux machine on this computer')
  const [component, setComponent] = useState(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const host = useRef(null)
  const session = useRef(null)

  useEffect(() => {
    let alive = true
    desktopApi.components()
      .then((d) => { if (alive) setComponent((d.components || []).find((c) => c.id === 'linux') || null) })
      .catch((e) => { if (alive) setError(errMsg(e)) })
    return () => { alive = false }
  }, [])

  const stop = useCallback(() => {
    session.current?.()
    session.current = null
    setRunning(false)
  }, [])
  useEffect(() => stop, [stop])

  const start = () => {
    if (session.current) return
    setError('')
    const term = new Terminal({ cols: 100, rows: 30, scrollback: 2000, fontSize: 13, convertEol: false })
    const fit = new FitAddon()
    term.loadAddon(fit)
    term.open(host.current)
    term.write('Starting Linux. This takes up to a minute.\r\n')
    const worker = new Worker('/real-linux-worker.js')
    worker.onmessage = ({ data }) => {
      if (data.type === 'output') term.write(data.bytes)
      else setError('The Linux files could not be read. Remove the component and download it again.')
    }
    worker.onerror = () => setError('The emulator stopped with an error.')
    const typed = term.onData((text) => worker.postMessage({ type: 'input', text }))
    worker.postMessage({ type: 'start', base: `${window.location.origin}/api/desktop/components/linux/files/` })
    session.current = () => { typed.dispose(); worker.terminate(); term.dispose() }
    setRunning(true)
    term.focus()
  }

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 py-8 space-y-3">
      <h1 className="font-display text-2xl font-bold text-white m-0">Real Linux</h1>
      <p className="text-sm text-surface-400 m-0">
        A real Alpine Linux kernel and BusyBox shell in an emulator inside this window. It has no network, so packages
        cannot be installed, and its files are gone when you stop it. Labs are graded on the simulated machines, not here.
      </p>
      {component && !component.installed && (
        <p className="text-sm text-amber-300 m-0">
          This needs an optional download. <Link className="underline" to="/desktop">Get &quot;{component.name}&quot; in Settings</Link>.
        </p>
      )}
      <div className="flex gap-2">
        <button type="button" className="btn-primary text-sm" onClick={start} disabled={running || !component?.installed}>Start Linux</button>
        <button type="button" className="btn-secondary text-sm" onClick={stop} disabled={!running}>Stop</button>
      </div>
      {error && <p role="alert" className="text-sm text-amber-300 m-0">{error}</p>}
      <div ref={host} className="rounded-xl overflow-auto bg-black p-2 min-h-[120px]" aria-label="Linux terminal" />
    </div>
  )
}
