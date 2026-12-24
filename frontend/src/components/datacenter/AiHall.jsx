import { Component, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { lazyWithRetry } from '../../utils/lazyWithRetry'
import { detectWebGL } from './webglSupport'
import { useGlRecovery } from './glRecovery'
import { ROOMS } from './aiHallLayout'
import './AiHall.css'

const LazyScene = lazyWithRetry(() => import('./AiHallScene'))
const LOW_KEY = 'fixitlab.dc.aihall.low'
const HOT_SWAP = ['drive', 'psu', 'fan']
const KIND_LABEL = { gpu: 'GPUs', cpu: 'CPUs', dimm: 'Memory (DIMMs)', drive: 'NVMe drives', nic: 'Network adapters', psu: 'Power supplies', fan: 'Fans' }
const STATUS_LABEL = { up: 'Running', off: 'Powered off', 'no-power': 'No power', 'post-failed': 'POST failed' }

class SceneBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  render() {
    if (this.state.failed) {
      return <div className="aih-fallback" role="alert">The 3D view could not load. Everything can still be done from the panel on the right.</div>
    }
    return this.props.children
  }
}

const readLow = () => {
  try { return window.localStorage?.getItem(LOW_KEY) === '1' } catch { return false }
}

/** Terminal of the workstation; `ssh` moves the session onto a server. */
function Terminal({ exec, session, setSession }) {
  const { host, lines, history } = session
  const [line, setLine] = useState('')
  const [cursor, setCursor] = useState(-1)
  const end = useRef(null)
  const input = useRef(null)
  const queue = useRef(Promise.resolve())
  const hostRef = useRef(host)
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'end' }) }, [lines])
  useEffect(() => { input.current?.focus() }, [])

  const promptFor = (h) => (h === 'workstation' ? 'tech@workstation:~$' : `root@${h}:~#`)
  const prompt = promptFor(host)

  // Commands typed while one is still running are queued, and run on the host the previous one left us on.
  const submit = (e) => {
    e.preventDefault()
    const cmd = line.trim()
    setLine('')
    setCursor(-1)
    queue.current = queue.current.then(async () => {
      if (cmd === 'clear') { setSession((s) => ({ ...s, lines: [] })); return }
      const from = hostRef.current
      const res = cmd ? await exec(cmd, from) : { ok: true, output: '', host: from }
      if (res.ok) hostRef.current = res.host
      const out = res.ok ? res.output : res.error
      setSession((s) => ({
        host: hostRef.current,
        history: cmd ? [...s.history, cmd].slice(-100) : s.history,
        lines: [...s.lines, `${promptFor(from)} ${cmd}`, ...(out ? [out] : [])].slice(-300),
      }))
    })
  }

  const onKeyDown = (e) => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
    e.preventDefault()
    const next = e.key === 'ArrowUp' ? Math.min(history.length - 1, cursor + 1) : Math.max(-1, cursor - 1)
    setCursor(next)
    setLine(next < 0 ? '' : history[history.length - 1 - next])
  }

  return (
    <div className="aih-term" onClick={() => input.current?.focus()}>
      <pre data-testid="aih-term-output">{lines.join('\n')}</pre>
      <form onSubmit={submit}>
        <span>{prompt}</span>
        <input ref={input} value={line} onChange={(e) => setLine(e.target.value)} onKeyDown={onKeyDown}
          aria-label="Terminal command" autoComplete="off" autoCapitalize="off" spellCheck={false} />
      </form>
      <div ref={end} />
    </div>
  )
}

/** The web page a server's BMC serves. Every request goes over the simulated out-of-band network. */
function BmcConsole({ hall, exec }) {
  const [ip, setIp] = useState(hall.servers[0].bmc_ip)
  const [user, setUser] = useState('')
  const [password, setPassword] = useState('')
  const [signedIn, setSignedIn] = useState(false)
  const [error, setError] = useState('')
  const [page, setPage] = useState({ title: '', text: '' })
  const quote = (v) => `'${v.replace(/'/g, '')}'`
  const ipmi = (command) => exec(`ipmitool -I lanplus -H ${ip} -U ${quote(user)} -P ${quote(password)} ${command}`, 'workstation')

  const show = async (title, command) => {
    const res = await ipmi(command)
    const text = res.ok ? res.output : res.error
    if (text.startsWith('Error:')) { setSignedIn(false); setError(text); return }
    setPage({ title, text })
  }
  const login = async (e) => {
    e.preventDefault()
    setError('')
    const res = await ipmi('chassis status')
    const text = res.ok ? res.output : res.error
    if (text.startsWith('Error:')) { setError(text); return }
    setSignedIn(true)
    setPage({ title: 'Power status', text })
  }

  return (
    <div className="aih-bmc">
      <label>BMC address
        <select value={ip} onChange={(e) => { setIp(e.target.value); setSignedIn(false); setError('') }}>
          {hall.servers.map((s) => <option key={s.id} value={s.bmc_ip}>{s.bmc_ip} ({s.id})</option>)}
        </select>
      </label>
      {!signedIn ? (
        <form onSubmit={login}>
          <label>User<input value={user} onChange={(e) => setUser(e.target.value)} autoComplete="off" /></label>
          <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="off" /></label>
          <button type="submit">Sign in to BMC</button>
          <p className="aih-hint">Training credentials: {hall.bmc_user} / {hall.bmc_password}</p>
        </form>
      ) : (
        <>
          <div className="aih-row">
            <button type="button" onClick={() => show('Power status', 'chassis status')}>Status</button>
            <button type="button" onClick={() => show('Power on', 'chassis power on')}>Power on</button>
            <button type="button" onClick={() => show('Power off', 'chassis power off')}>Power off</button>
            <button type="button" onClick={() => show('Power cycle', 'chassis power cycle')}>Power cycle</button>
            <button type="button" onClick={() => show('Sensors', 'sensor')}>Sensors</button>
            <button type="button" onClick={() => show('Event log (SEL)', 'sel list')}>Event log</button>
            <button type="button" onClick={() => show('Event log', 'sel clear')}>Clear log</button>
            <button type="button" onClick={() => show('Inventory', 'fru')}>Inventory</button>
          </div>
          <h4>{page.title}</h4>
          <pre data-testid="aih-bmc-output">{page.text}</pre>
        </>
      )}
      {error && <p className="aih-error" role="alert">{error}</p>}
    </div>
  )
}

function Workstation({ hall, exec, session, setSession, onClose }) {
  const [tab, setTab] = useState('term')
  useEffect(() => {
    const onKey = (e) => { if (e.code === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="aih-ws" role="dialog" aria-label="Workstation">
      <header>
        <button type="button" aria-pressed={tab === 'term'} onClick={() => setTab('term')}>Terminal</button>
        <button type="button" aria-pressed={tab === 'bmc'} onClick={() => setTab('bmc')}>BMC web console</button>
        <span>{hall.workstation_ip} · type help</span>
        <button type="button" onClick={onClose}>Stand up (Esc)</button>
      </header>
      {tab === 'term' ? <Terminal exec={exec} session={session} setSession={setSession} /> : <BmcConsole hall={hall} exec={exec} />}
    </div>
  )
}

function ServerDetail({ server, selection, select, view, setView, act, busy }) {
  const part = server.parts.find((p) => p.id === selection.part)
  const cable = server.cables.find((c) => c.id === selection.cable)
  const power = (op) => act('aihall_power', { server: server.id, op })
  return (
    <section aria-label={`Server ${server.id}`}>
      <button type="button" className="aih-link" onClick={() => { select(null); setView('walk') }}>&larr; All servers</button>
      <h3>{server.id} <small>{server.vendor} {server.model}</small></h3>
      <p>Rack {server.rack} U{server.u} · OS {server.os_ip} · BMC {server.bmc_ip}</p>
      <p data-testid="aih-status">
        <b className={`aih-badge ${server.status}`}>{STATUS_LABEL[server.status]}</b> {server.watts} W
        {server.gpu_temp != null && ` · GPU ${server.gpu_temp} °C`}{server.throttling && ' · throttling'}
      </p>
      <div className="aih-row">
        <button type="button" aria-pressed={view === 'service'} onClick={() => setView('service')}>Pull out on lift</button>
        <button type="button" aria-pressed={view === 'rear'} onClick={() => setView('rear')}>Look at rear</button>
        <button type="button" aria-pressed={view === 'walk'} onClick={() => setView('walk')}>Step back</button>
      </div>
      <div className="aih-row">
        {server.power === 'on'
          ? <button type="button" disabled={busy} onClick={() => power('off')}>Power off</button>
          : <button type="button" disabled={busy} onClick={() => power('on')}>Power on</button>}
        <button type="button" disabled={busy} onClick={() => power('cycle')}>Power cycle</button>
        <button type="button" disabled={busy} onClick={() => act('aihall_lid', { server: server.id, open: !server.lid_open })}>
          {server.lid_open ? 'Close lid' : 'Open lid'}
        </button>
      </div>

      {part && (
        <div className="aih-selected" data-testid="aih-selected">
          <b>{part.slot}</b> · {part.label}
          <br />{part.present ? `Serial ${part.serial} · ${part.health === 'ok' ? 'healthy' : 'FAILED'}` : 'Slot is empty'}
          <br /><em>{HOT_SWAP.includes(part.kind) ? 'Hot-swappable' : 'Needs: server off, all power cords out, lid open'}</em>
          <div className="aih-row">
            {part.present
              ? <button type="button" disabled={busy} onClick={() => act('aihall_part', { server: server.id, part: part.id, op: 'remove' })}>Remove {part.slot}</button>
              : <button type="button" disabled={busy} onClick={() => act('aihall_part', { server: server.id, part: part.id, op: 'install' })}>Install new part in {part.slot}</button>}
          </div>
        </div>
      )}
      {cable && (
        <div className="aih-selected" data-testid="aih-selected">
          <b>{cable.port}</b> {cable.type} cable to {cable.to} · {cable.connected ? 'connected' : 'UNPLUGGED'}
          <div className="aih-row">
            <button type="button" disabled={busy} onClick={() => act('aihall_cable', { server: server.id, cable: cable.id, connected: !cable.connected })}>
              {cable.connected ? `Unplug ${cable.port}` : `Plug in ${cable.port}`}
            </button>
          </div>
        </div>
      )}

      {Object.keys(KIND_LABEL).map((kind) => (
        <div key={kind} className="aih-group">
          <span>{KIND_LABEL[kind]}</span>
          <div>
            {server.parts.filter((p) => p.kind === kind).map((p) => (
              <button type="button" key={p.id} aria-pressed={selection.part === p.id}
                className={!p.present ? 'empty' : p.health !== 'ok' ? 'bad' : ''}
                title={!p.present ? 'empty slot' : p.health}
                onClick={() => select({ server: server.id, part: p.id })}>{p.slot}</button>
            ))}
          </div>
        </div>
      ))}
      <div className="aih-group">
        <span>Cables (rear)</span>
        <div>
          {server.cables.map((c) => (
            <button type="button" key={c.id} aria-pressed={selection.cable === c.id} className={c.connected ? '' : 'bad'}
              title={`${c.type} to ${c.to}`} onClick={() => select({ server: server.id, cable: c.id })}>
              {c.type === 'power' ? `${c.port} cord` : c.port}
            </button>
          ))}
        </div>
      </div>
    </section>
  )
}

function Overview({ hall, select, setView, act, busy, selection }) {
  const plant = [
    ...hall.ups.map((u) => ({ id: u.id, on: u.online })),
    ...hall.pdus.map((u) => ({ id: u.id, on: u.on })),
    ...hall.cracs.map((u) => ({ id: u.id, on: u.running })),
  ]
  return (
    <section>
      <h3>Shift tickets</h3>
      {hall.issues.length === 0
        ? <p className="aih-ok" data-testid="aih-healthy">All systems healthy.</p>
        : (
          <ul className="aih-issues">
            {hall.issues.map((i) => <li key={`${i.server}-${i.text}`}>{i.server ? <b>{i.server}: </b> : null}{i.text}</li>)}
          </ul>
        )}
      <h3>GPU servers</h3>
      {hall.servers.map((s) => (
        <button type="button" key={s.id} className="aih-server" onClick={() => { select({ server: s.id }); setView('service') }}>
          <b>{s.id}</b> {s.vendor} · rack {s.rack} U{s.u}
          <span className={`aih-badge ${s.status}`}>{STATUS_LABEL[s.status]}</span>
        </button>
      ))}
      <h3>Power and cooling <small>inlet {hall.inlet_c} °C</small></h3>
      {plant.map((u) => (
        <div key={u.id} className={`aih-unit${selection?.unit === u.id ? ' sel' : ''}`}>
          <span>{u.id}</span><span className={u.on ? 'aih-ok' : 'aih-error'}>{u.on ? 'on' : 'off'}</span>
          <button type="button" disabled={busy} onClick={() => act('aihall_plant', { unit: u.id, on: !u.on })}>
            {u.on ? `Switch off ${u.id}` : `Switch on ${u.id}`}
          </button>
        </div>
      ))}
    </section>
  )
}

/** Walkable AI GPU hall: 3D view, service panel and workstation over the server-side hall model. */
export default function AiHall({ hall, onAction, onClose }) {
  const [selection, select] = useState(null)
  const [view, setView] = useState('walk')
  const [teleport, setTeleport] = useState({ room: 'hall', n: 0 })
  const [deskOpen, setDeskOpen] = useState(false)
  const [session, setSession] = useState({ host: 'workstation', lines: ['Workstation ready. Type help.'], history: [] })
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState(false)
  const [low, setLow] = useState(readLow)
  const [fps, setFps] = useState(0)
  const [webgl] = useState(() => detectWebGL())
  const { glGeneration, glLost, onContextLost, onContextRestored } = useGlRecovery()
  const busyRef = useRef(false)

  const act = useCallback(async (action, payload) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    const res = await onAction(action, payload)
    busyRef.current = false
    setBusy(false)
    setNotice({ ok: res?.ok !== false, text: res?.ok === false ? res.error : res?.message })
  }, [onAction])
  const exec = useCallback((line, host) => onAction('aihall_exec', { line, host }), [onAction])

  const goRoom = (room) => {
    setView('walk')
    setTeleport((t) => ({ room, n: t.n + 1 }))
  }
  const onSceneSelect = useCallback((sel) => {
    select(sel)
    // Clicking a closed server from across the room brings it out; parts and cables keep the current view.
    if (sel.server && !sel.part && !sel.cable) setView((v) => (v === 'walk' ? 'service' : v))
    else if (sel.cable) setView((v) => (v === 'walk' ? 'rear' : v))
    else if (sel.unit) setView('walk')
  }, [])
  const openDesk = useCallback(() => { setDeskOpen(true); setView('walk') }, [])
  const closeDesk = useCallback(() => setDeskOpen(false), [])
  const toggleLow = () => {
    setLow((v) => {
      try { window.localStorage?.setItem(LOW_KEY, v ? '0' : '1') } catch { /* private mode */ }
      return !v
    })
  }

  useEffect(() => {
    if (!notice) return undefined
    const t = setTimeout(() => setNotice(null), 5000)
    return () => clearTimeout(t)
  }, [notice])

  const server = hall.servers.find((s) => s.id === selection?.server)

  return (
    <div className="aih-root">
      <header className="aih-bar">
        <button type="button" onClick={onClose}>&larr; Back to console</button>
        <strong>AI GPU Hall</strong>
        <nav aria-label="Rooms">
          {Object.entries(ROOMS).map(([id, r]) => <button type="button" key={id} onClick={() => goRoom(id)}>{r.label}</button>)}
        </nav>
        <button type="button" onClick={openDesk}>Open workstation</button>
        <button type="button" aria-pressed={low} onClick={toggleLow}>Low graphics</button>
      </header>
      <div className="aih-main">
        <div className="aih-view" onContextMenu={(e) => e.preventDefault()}>
          {!webgl.ok ? (
            <div className="aih-fallback">3D is not available on this device. Everything can still be done from the panel on the right.</div>
          ) : glLost === 'failed' ? (
            <div className="aih-fallback" role="alert">The graphics device keeps resetting. Your lab is safe: carry on from the panel on the right.</div>
          ) : (
            <SceneBoundary>
              <Suspense fallback={<div className="aih-fallback">Loading the hall…</div>}>
                <LazyScene hall={hall} selection={selection} view={view} teleport={teleport} low={low} walking={!deskOpen}
                  glKey={glGeneration} onSelect={onSceneSelect} onWorkstation={openDesk}
                  onContextLost={onContextLost} onContextRestored={onContextRestored} onFps={setFps} />
              </Suspense>
            </SceneBoundary>
          )}
          {glLost === 'restoring' && <div className="aih-overlay-note" role="status">The graphics device was reset. Restoring the hall…</div>}
          <div className="aih-help">WASD walk · drag to look · Shift run · click a server, part, cable or unit <span data-testid="aih-fps">{fps ? `· ${fps} FPS` : ''}</span></div>
          {notice?.text && <div className={`aih-notice ${notice.ok ? '' : 'bad'}`} role="status">{notice.text}</div>}
          {deskOpen && <Workstation hall={hall} exec={exec} session={session} setSession={setSession} onClose={closeDesk} />}
        </div>
        <aside className="aih-panel">
          {server
            ? <ServerDetail server={server} selection={selection} select={select} view={view} setView={setView} act={act} busy={busy} />
            : <Overview hall={hall} select={select} setView={setView} act={act} busy={busy} selection={selection} />}
          <p className="aih-hint">Training simulation: three GPU servers, their cabling and room plant, with a simulated shell and BMC. Nothing here talks to real hardware, and it is not graded.</p>
        </aside>
      </div>
    </div>
  )
}
