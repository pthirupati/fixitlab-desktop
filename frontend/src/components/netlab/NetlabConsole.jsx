import { useCommandEditor } from '../editor/useCommandEditor'
import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Lock, Router, Server, Monitor, Layers, Info, ChevronDown, ChevronRight } from 'lucide-react'
import { netlabApi } from '../../api/netlab'
import LabChromeBar from '../lab/LabChromeBar'
import { simPanelRoot } from '../../utils/simLayout'
import { useSimSession } from '../sim/shared'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { mouseOnly } from '../../utils/a11y'

const ACCENT = '#14b8a6'

const KIND_STYLE = {
  router: { fill: '#0f3d3a', stroke: '#2dd4bf', label: 'Router', Icon: Router },
  switch: { fill: '#14304f', stroke: '#60a5fa', label: 'Switch', Icon: Layers },
  host: { fill: '#2b2f3a', stroke: '#94a3b8', label: 'Host', Icon: Monitor },
  server: { fill: '#3a2b3d', stroke: '#c084fc', label: 'Server', Icon: Server },
}
const LINK_COLOR = { up: '#34d399', down: '#ef4444', warn: '#f59e0b' }

/** Colour of one interface end: green up/up, amber up/down (no carrier on the far side), red err-disabled or protocol down, grey admin down. */
function ifaceDot(devices, devName, ifName) {
  const d = devices.find((x) => x.name === devName)
  const i = d?.ifaces?.find((x) => x.name === ifName)
  if (!i) return { fill: '#64748b', label: 'unknown' }
  if (i.errdisabled) return { fill: '#ef4444', label: 'err-disabled' }
  if (i.status === 'administratively down') return { fill: '#64748b', label: 'administratively down' }
  if (i.protocol === 'up') return { fill: '#34d399', label: 'up' }
  return { fill: '#f59e0b', label: 'line protocol down' }
}

function endPoint(a, b, r) {
  const dx = b.x - a.x
  const dy = b.y - a.y
  const len = Math.hypot(dx, dy) || 1
  return { x: a.x + (dx / len) * r, y: a.y + (dy / len) * r }
}

function Topology({ state, selected, onSelect }) {
  const { layout: stateLayout, devices: stateDevices } = state || {}
  const devices = useMemo(() => stateDevices || [], [stateDevices])
  const pos = useMemo(() => {
    const layout = stateLayout || {}
    const out = {}
    devices.forEach((d, i) => {
      const p = layout[d.name]
      out[d.name] = p ? { x: p[0], y: p[1] } : { x: 90 + (i % 5) * 190, y: 90 + Math.floor(i / 5) * 150 }
    })
    return out
  }, [devices, stateLayout])
  const links = state?.links || []
  const box = useMemo(() => {
    const pts = Object.values(pos)
    if (!pts.length) return '0 0 1000 400'
    const xs = pts.map((p) => p.x)
    const ys = pts.map((p) => p.y)
    const x0 = Math.min(...xs) - 80
    const y0 = Math.min(...ys) - 70
    return `${x0} ${y0} ${Math.max(...xs) + 80 - x0} ${Math.max(...ys) + 105 - y0}`
  }, [pos])
  return (
    <svg viewBox={box} preserveAspectRatio="xMidYMid meet" className="w-full h-full" role="img" aria-label="Network topology" data-testid="netlab-topology">
      {links.map((l) => {
        const a = pos[l.a[0]]
        const b = pos[l.b[0]]
        if (!a || !b) return null
        const same = l.a[0] === l.b[0]
        const mx = (a.x + b.x) / 2
        const my = (a.y + b.y) / 2
        return (
          <g key={l.id} data-testid={`netlab-link-${l.id}`} data-status={l.status}>
            {same ? (
              <path d={`M ${a.x + 22} ${a.y - 10} q 52 -58 0 -58 q -52 0 0 58`} fill="none" stroke={LINK_COLOR[l.status] || '#64748b'} strokeWidth="2" strokeDasharray={l.status === 'up' ? '' : '5 4'} />
            ) : (
              <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={LINK_COLOR[l.status] || '#64748b'} strokeWidth="2" strokeDasharray={l.status === 'down' ? '5 4' : ''} />
            )}
            {!same && (() => {
              const da = ifaceDot(devices, l.a[0], l.a[1])
              const db = ifaceDot(devices, l.b[0], l.b[1])
              const pa = endPoint(a, b, 34)
              const pb = endPoint(b, a, 34)
              return (
                <>
                  <circle cx={pa.x} cy={pa.y} r="4.5" fill={da.fill} stroke="#0b1220" strokeWidth="1.5" data-testid={`netlab-end-${l.id}-a`} data-state={da.label}><title>{`${l.a[0]} ${l.a[1]}: ${da.label}`}</title></circle>
                  <circle cx={pb.x} cy={pb.y} r="4.5" fill={db.fill} stroke="#0b1220" strokeWidth="1.5" data-testid={`netlab-end-${l.id}-b`} data-state={db.label}><title>{`${l.b[0]} ${l.b[1]}: ${db.label}`}</title></circle>
                  {l.speed ? <text x={mx} y={my + 14} fontSize="9" fill="#64748b" textAnchor="middle">{l.speed >= 1000 ? `${l.speed / 1000}G` : `${l.speed}M`}</text> : null}
                </>
              )
            })()}
            {!same && (
              <>
                <text x={a.x + (b.x - a.x) * 0.2} y={a.y + (b.y - a.y) * 0.2 - 4} fontSize="9" fill="#94a3b8" textAnchor="middle">{l.a[1]}</text>
                <text x={a.x + (b.x - a.x) * 0.8} y={a.y + (b.y - a.y) * 0.8 - 4} fontSize="9" fill="#94a3b8" textAnchor="middle">{l.b[1]}</text>
              </>
            )}
            {l.status !== 'up' && !same && <text x={mx} y={my - 6} fontSize="10" fill={LINK_COLOR[l.status]} textAnchor="middle">{l.note}</text>}
          </g>
        )
      })}
      {devices.map((d) => {
        const p = pos[d.name]
        const k = KIND_STYLE[d.kind] || KIND_STYLE.host
        const sel = selected === d.name
        const ips = d.ifaces.filter((i) => i.ip).map((i) => `${i.name} ${i.ip}/${i.plen}`).join('\n')
        return (
          <g key={d.name} transform={`translate(${p.x},${p.y})`} style={{ cursor: 'pointer' }} onClick={() => onSelect(d.name)}
            data-testid={`netlab-node-${d.name}`} role="button" tabIndex={0} aria-label={`Open console on ${d.name}`}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') onSelect(d.name) }}>
            <title>{`${d.name}${d.role ? ` - ${d.role}` : ''}\n${ips}`}</title>
            {d.kind === 'router' ? <circle r="26" fill={k.fill} stroke={sel ? '#fff' : k.stroke} strokeWidth={sel ? 3 : 2} />
              : d.kind === 'switch' ? <rect x="-30" y="-20" width="60" height="40" rx="4" fill={k.fill} stroke={sel ? '#fff' : k.stroke} strokeWidth={sel ? 3 : 2} />
                : <rect x="-26" y="-18" width="52" height="36" rx="10" fill={k.fill} stroke={sel ? '#fff' : k.stroke} strokeWidth={sel ? 3 : 2} />}
            <text y="4" textAnchor="middle" fontSize="10" fill="#e2e8f0" fontWeight="600">{d.kind === 'router' ? 'RTR' : d.kind === 'switch' ? 'SW' : d.kind === 'server' ? 'SRV' : 'PC'}</text>
            <text y="42" textAnchor="middle" fontSize="12" fill="#f1f5f9" fontWeight="600">{d.name}</text>
            {d.locked && <text y="-30" textAnchor="middle" fontSize="11" fill="#fbbf24">read-only</text>}
            {d.unsaved && <text x="30" y="-16" fontSize="16" fill="#fbbf24" fontWeight="700" data-testid={`netlab-unsaved-${d.name}`}><title>Running configuration differs from the startup configuration (not saved)</title>*</text>}
            {d.ifaces.some((i) => i.errdisabled) && <circle cx="-26" cy="-16" r="5" fill="#ef4444" data-testid={`netlab-errdis-${d.name}`}><title>A port on this device is err-disabled</title></circle>}
          </g>
        )
      })}
    </svg>
  )
}

export default function NetlabConsole({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend, hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false,
}) {
  const slug = scenario?.slug || ''
  const { state, setState, loading } = useSimSession(sessionId, slug, netlabApi)
  const [device, setDevice] = useState(null)
  const [value, setValue] = useState('')
  const [hist, setHist] = useState({})
  const [pos, setPos] = useState(-1)
  const [busy, setBusy] = useState(false)
  const [labOpen, setLabOpen] = useState(true)
  const [ticketOpen, setTicketOpen] = useState(true)
  const [pending, setPending] = useState({})
  const queue = useRef(Promise.resolve())
  const endRef = useRef(null)
  const inputRef = useRef(null)

  const devices = state?.devices || []
  const graded = !!state?.graded
  const lab = state?.lab || null
  const current = device || state?.console || devices[0]?.name || null
  const dev = devices.find((d) => d.name === current) || null
  const scroll = (state?.scroll?.[current] || []).concat(pending[current] || [])

  useEffect(() => {
    if (endRef.current?.scrollIntoView) endRef.current.scrollIntoView({ block: 'end' })
  }, [state, pending, current])

  const select = (name) => {
    setDevice(name)
    setPos(-1)
    setValue('')
    if (inputRef.current) inputRef.current.focus()
  }

  const [clabOpen, setClabOpen] = useState(false)
  const [clabText, setClabText] = useState('')
  const [clabNote, setClabNote] = useState(null)

  const importClab = async () => {
    setClabNote(null)
    try {
      const res = await netlabApi.importClab(sessionId, clabText)
      if (res?.ok === false) { setClabNote({ ok: false, text: res.error }); return }
      if (res?.state) setState(res.state)
      setDevice(null)
      setPending({})
      setHist({})
      setClabNote({ ok: true, text: res?.message || 'Imported.' })
    } catch (e) {
      setClabNote({ ok: false, text: e?.response?.data?.error || 'The topology could not be imported.' })
    }
  }

  const editorDevice = useRef('')
  const editor = useCommandEditor({
    save: (file, content) => netlabApi.editorSave(sessionId, { device: editorDevice.current, path: file.path, content }),
  })

  // Lines run strictly in order: a fast typist never loses a command, and each device keeps its own scrollback on the engine.
  const runLine = (line) => {
    const target = current
    queue.current = queue.current.then(async () => {
      setBusy(true)
      setPending((p) => ({ ...p, [target]: [{ prompt: dev?.prompt || '$', cmd: line, out: '', ok: true, pending: true }] }))
      try {
        const res = await netlabApi.cli(sessionId, target, line)
        if (res?.editor) { editorDevice.current = target; editor.open(res.editor) }
        if (res?.state) setState(res.state)
        else if (res?.ok === false) {
          setPending((p) => ({ ...p, [target]: [{ prompt: dev?.prompt || '$', cmd: line, out: res.error || 'The engine rejected the request.', ok: false }] }))
          return
        }
      } catch (e) {
        setPending((p) => ({ ...p, [target]: [{ prompt: dev?.prompt || '$', cmd: line, out: e?.response?.data?.error || 'The lab console could not reach the engine.', ok: false }] }))
        return
      } finally {
        setBusy(false)
      }
      setPending((p) => ({ ...p, [target]: [] }))
    })
    return queue.current
  }

  const submit = async (e) => {
    e.preventDefault()
    const line = value.trim()
    // an empty line is meaningful on an IOS console: Enter answers a "[confirm]" prompt
    if ((!line && dev?.os !== 'ios') || !current) return
    setHist((h) => ({ ...h, [current]: [...(h[current] || []), line] }))
    setPos(-1)
    setValue('')
    await runLine(line)
  }

  const history = (name) => {
    const server = (state?.scroll?.[name] || []).map((l) => l.cmd).filter(Boolean)
    const local = hist[name] || []
    return [...server.filter((c) => !local.includes(c)), ...local].filter((c, i, arr) => i === 0 || c !== arr[i - 1])
  }

  const complete = async () => {
    if (!current || busy) return
    try {
      const res = await netlabApi.complete(sessionId, current, value)
      if (res?.ok === false) return
      if (typeof res?.line === 'string') setValue(res.line)
      if ((res?.completions || []).length > 1) {
        setPending((p) => ({ ...p, [current]: [{ prompt: dev?.prompt || '$', cmd: `${value}<TAB>`, out: res.completions.join('  '), ok: true, pending: true }] }))
      } else {
        setPending((p) => ({ ...p, [current]: [] }))
      }
    } catch {
      /* completion is a convenience: a failed request leaves the line as typed */
    }
  }

  const questionMark = async () => {
    const line = `${value}?`
    setPending((p) => ({ ...p, [current]: [{ prompt: dev?.prompt || '$', cmd: line, out: '', ok: true, pending: true }] }))
    try {
      const res = await netlabApi.cli(sessionId, current, line)
      if (res?.state) setState(res.state)
    } finally {
      setPending((p) => ({ ...p, [current]: [] }))
    }
  }

  const onKeyDown = (e) => {
    const h = history(current)
    if (e.key === 'Tab') {
      e.preventDefault()
      complete()
      return
    }
    if (e.key === '?' && dev?.os === 'ios') {
      e.preventDefault()
      questionMark()
      return
    }
    if (e.ctrlKey && (e.key === 'c' || e.key === 'C')) {
      e.preventDefault()
      setValue('')
      setPos(-1)
      return
    }
    if (e.ctrlKey && (e.key === 'z' || e.key === 'Z') && dev?.os === 'ios') {
      e.preventDefault()
      setValue('')
      runLine('end')
      return
    }
    if (e.ctrlKey && (e.key === 'l' || e.key === 'L') && dev?.os === 'linux') {
      e.preventDefault()
      runLine('clear')
      return
    }
    if (e.key === 'ArrowUp' && h.length) {
      e.preventDefault()
      const next = pos === -1 ? h.length - 1 : Math.max(0, pos - 1)
      setPos(next)
      setValue(h[next])
    } else if (e.key === 'ArrowDown' && pos !== -1) {
      e.preventDefault()
      const next = pos + 1
      if (next >= h.length) { setPos(-1); setValue('') } else { setPos(next); setValue(h[next]) }
    }
  }

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: embedded ? (onToggleTerminal || undefined) : onExit,
    hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : 'Terminal',
  }

  if (loading || !state) {
    return (
      <div className={simPanelRoot(embedded, 'bg-[#0b1220] text-slate-200')}>
        <LabChromeBar title="Network Lab Console" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center text-sm text-slate-400">Loading the network...</div>
      </div>
    )
  }

  const placeholder = dev?.os === 'ios' ? 'show ip interface brief' : 'ip addr'

  return (
    <div className={simPanelRoot(embedded, 'bg-[#0b1220] text-slate-200')} data-testid="netlab-console">
      <LabChromeBar title="Network Lab Console" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
      {editor.overlay}
      <div className="flex flex-1 min-h-0">
        <main className="flex-1 min-w-0 flex flex-col">
          {state.lab_ticket && (
            <section className="border-b border-slate-700 bg-[#101a2c]">
              <button type="button" className="w-full flex items-center gap-2 px-4 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-300"
                onClick={() => setTicketOpen((v) => !v)} aria-expanded={ticketOpen} data-testid="netlab-ticket-toggle">
                {ticketOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />} Ticket
              </button>
              {ticketOpen && (
                <div className="px-4 pb-3 text-sm text-slate-200 leading-relaxed" data-testid="netlab-ticket">
                  <p>{state.lab_ticket}</p>
                  {(state.lab_limitations || []).length > 0 && (
                    <details className="mt-2 text-xs text-slate-400">
                      <summary className="cursor-pointer inline-flex items-center gap-1"><Info size={12} /> Limitations of this model</summary>
                      <ul className="list-disc ml-5 mt-1 space-y-1">{state.lab_limitations.map((l) => <li key={l}>{l}</li>)}</ul>
                    </details>
                  )}
                </div>
              )}
            </section>
          )}
          {!graded && state.goal?.objective && (
            <div className="px-4 py-2 text-xs bg-[#101a2c] border-b border-slate-700 text-slate-300 flex items-start gap-3">
              <span className="flex-1">{state.goal.objective}</span>
              <button type="button" className="shrink-0 px-2 py-0.5 rounded border border-teal-700 text-teal-300" aria-expanded={clabOpen}
                onClick={() => setClabOpen((v) => !v)} data-testid="netlab-clab-toggle">Import containerlab topology</button>
            </div>
          )}
          {!graded && clabOpen && (
            <div className="px-4 py-2 bg-[#101a2c] border-b border-slate-700 text-xs" data-testid="netlab-clab-panel">
              <textarea aria-label="containerlab topology YAML" data-testid="netlab-clab-input" value={clabText} onChange={(e) => setClabText(e.target.value)}
                rows={8} spellCheck={false} placeholder={'name: mylab\ntopology:\n  nodes:\n    pc1: {kind: linux, image: alpine}\n'}
                className="w-full font-mono text-[0.75rem] bg-[#0d1117] border border-slate-700 rounded p-2 text-slate-200" />
              <div className="flex items-center gap-3 mt-1">
                <button type="button" className="px-3 py-1 rounded bg-teal-600 text-white disabled:opacity-40" disabled={!clabText.trim()} onClick={importClab} data-testid="netlab-clab-import">Import (replaces this network)</button>
                {clabNote && <span role="status" className={clabNote.ok ? 'text-emerald-300' : 'text-red-300'} data-testid="netlab-clab-note">{clabNote.text}</span>}
              </div>
            </div>
          )}
          {(state.alerts || []).length > 0 && (
            <div className="px-4 py-2 text-sm bg-red-950/60 border-b border-red-800 text-red-200 flex items-center gap-2" role="alert" data-testid="netlab-alerts">
              <AlertTriangle size={14} /> {state.alerts.join(' | ')}
            </div>
          )}
          <div className="h-[34%] min-h-[190px] border-b border-slate-700 bg-[#0d1626] relative">
            <Topology state={state} selected={current} onSelect={select} />
            <div className="absolute left-3 bottom-2 text-2xs text-slate-500 flex gap-3">
              <span><span style={{ color: LINK_COLOR.up }}>--</span> up</span>
              <span><span style={{ color: LINK_COLOR.warn }}>--</span> degraded</span>
              <span><span style={{ color: LINK_COLOR.down }}>- -</span> down</span>
              <span>Click a device to open its console</span>
            </div>
          </div>
          <div className="flex flex-wrap gap-1 px-3 pt-2 bg-[#0b1220]" role="tablist" aria-label="Device consoles">
            {devices.map((d) => (
              <button key={d.name} type="button" role="tab" aria-selected={d.name === current} data-testid={`netlab-tab-${d.name}`}
                onClick={() => select(d.name)}
                className={`px-3 py-1 text-xs rounded-t border border-b-0 inline-flex items-center gap-1 ${d.name === current ? 'bg-[#0d1117] border-slate-500 text-white' : 'bg-[#131c2e] border-slate-700 text-slate-400 hover:text-slate-200'}`}>
                {d.locked && <Lock size={10} aria-label="read-only" />}{d.name}
              </button>
            ))}
          </div>
          <div className="flex-1 min-h-[180px] flex flex-col bg-[#0d1117] border-t border-slate-600 mx-3 mb-3 rounded-b border border-slate-700 overflow-hidden"
            {...mouseOnly(() => inputRef.current?.focus())}>
            {dev && (
              <div className="px-3 py-1 text-2xs text-slate-400 bg-[#161b22] border-b border-slate-700 flex flex-wrap gap-x-4" data-testid="netlab-device-info">
                <span className="font-semibold text-slate-200">{dev.name}</span>
                <span>{dev.role || KIND_STYLE[dev.kind]?.label}</span>
                {dev.uptime && <span data-testid="netlab-uptime" title="Time since the last boot of this device (a reload or reboot restarts it)">up {dev.uptime}{dev.boot_epoch ? ` (boot #${dev.boot_epoch})` : ''}</span>}
                {dev.unsaved && <span className="text-amber-300" data-testid="netlab-unsaved-badge" title="running-config differs from startup-config: a reload would lose the difference">unsaved config</span>}
                {dev.locked && <span className="text-amber-300">read-only: show, ping and traceroute only</span>}
                {dev.ifaces.filter((i) => i.ip).slice(0, 4).map((i) => (
                  <span key={i.name} className={i.status === 'up' && i.protocol === 'up' ? '' : 'text-red-300'}>{i.name} {i.ip}/{i.plen}</span>
                ))}
              </div>
            )}
            <pre className="flex-1 overflow-auto m-0 p-3 text-[0.75rem] leading-relaxed font-mono text-slate-200 whitespace-pre-wrap break-words" data-testid="netlab-terminal-output" aria-live="polite">
              <span className="text-slate-500">{dev?.os === 'ios' ? 'IOS-style console. `?` lists commands, `enable` / `configure terminal` as usual. Commands this lab does not model say so.\n' : 'Linux shell. Type `help` for the modelled commands (ip, ping, traceroute, curl, dig, dhclient, ...). Commands that are not modelled say so.\n'}</span>
              {scroll.map((l, i) => (
                <span key={i}>
                  <span className="text-emerald-400">{l.prompt}</span><span className="text-white">{l.cmd}{'\n'}</span>
                  {l.out ? <span className={l.ok === false ? 'text-amber-300' : ''}>{l.out + '\n'}</span> : null}
                </span>
              ))}
              <span ref={endRef} />
            </pre>
            <form onSubmit={submit} className="flex items-center gap-2 border-t border-slate-700 px-3 py-2 bg-[#161b22]">
              <span className="font-mono text-[0.75rem] text-emerald-400 shrink-0" data-testid="netlab-prompt">{dev?.prompt || '$'}</span>
              <input ref={inputRef} aria-label="Console command" data-testid="netlab-terminal-input"
                className="flex-1 bg-transparent outline-none font-mono text-[0.75rem] text-white placeholder-slate-600"
                value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={onKeyDown}
                placeholder={placeholder} autoComplete="off" spellCheck={false} autoFocus />
              <button type="submit" disabled={busy || !value.trim()} className="px-3 py-1 text-xs rounded bg-teal-600 text-white disabled:opacity-40">Run</button>
            </form>
          </div>
        </main>
        {graded && lab && labOpen && (
          <SimLabTasksPanel lab={lab} title={state.goal?.title || scenario?.title || 'Lab tasks'} accent={ACCENT} testPrefix="netlab"
            border="#1f3a4d" ink="#0b2a45" onCollapse={() => setLabOpen(false)} />
        )}
        {graded && lab && !labOpen && (
          <button type="button" className="absolute right-3 top-14 z-10 px-2 py-1 text-xs rounded bg-teal-700 text-white" onClick={() => setLabOpen(true)} data-testid="netlab-lab-tasks-open">
            Lab tasks {lab.done}/{lab.total}
          </button>
        )}
      </div>
    </div>
  )
}
