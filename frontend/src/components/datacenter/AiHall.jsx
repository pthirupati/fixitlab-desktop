import { Component, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { lazyWithRetry } from '../../utils/lazyWithRetry'
import { detectWebGL } from './webglSupport'
import { useGlRecovery } from './glRecovery'
import { AREA_LABEL, FLOOR_H, ROOMS, WALLS, areaAt, deviceCenter, levelOf } from './aiHallLayout'
import { DeviceDetail, Overview } from './aiHallPanels'
import { Workstation } from './aiHallWorkstation'
import { createHallAudio, serverSound } from './hallAudio'
import { arSupported, vrSupported } from './hallVr'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import './AiHall.css'

const LazyScene = lazyWithRetry(() => import('./AiHallScene'))
const LOW_KEY = 'fixitlab.dc.aihall.low'
const MUTE_KEY = 'fixitlab.dc.aihall.muted'
const ON_FLOOR = ['hall', 'hot', 'network', 'noc']

export class SceneBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  render() {
    if (this.state.failed) {
      return (
        <div className="aih-fallback" role="alert">
          <div>
            The 3D view could not load. Everything can still be done from the panel on the right.
            <div className="aih-row aih-center"><button type="button" onClick={() => { this.setState({ failed: false }); this.props.onRetry?.() }}>Try the 3D view again</button></div>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

const readFlag = (key) => {
  try { return window.localStorage?.getItem(key) === '1' } catch { return false }
}
const writeFlag = (key, on) => {
  try { window.localStorage?.setItem(key, on ? '1' : '0') } catch { /* private mode */ }
}

const startPose = (room) => {
  const { x, z, yaw, pitch, level } = ROOMS[room]
  return { x, z, yaw, pitch, y: level * FLOOR_H }
}

/** Floor plan with the walker on it. */
function MiniMap({ player }) {
  const [pose, setPose] = useState(() => ({ ...player.current }))
  useEffect(() => {
    // Keep the same object while the walker stands still, so React skips the re-render.
    const t = setInterval(() => setPose((prev) => {
      const next = player.current
      return prev.x === next.x && prev.y === next.y && prev.z === next.z && prev.yaw === next.yaw ? prev : { ...next }
    }), 200)
    return () => clearInterval(t)
  }, [player])
  const level = levelOf(pose.y)
  return (
    <svg className="aih-map" viewBox="-14.5 -12.5 29 35" aria-label={`Floor ${level + 1} map`} role="img">
      {WALLS[level].map((w, i) => <rect key={i} x={w.x - w.w / 2} y={w.z - w.d / 2} width={Math.max(w.w, 0.25)} height={Math.max(w.d, 0.25)} />)}
      <g transform={`translate(${pose.x} ${pose.z}) rotate(${(-pose.yaw * 180) / Math.PI})`}>
        <path d="M0 -1.3 L0.8 0.8 L-0.8 0.8 Z" className="me" />
      </g>
    </svg>
  )
}

/** Walkable AI datacenter: 3D building, service panel and workstation over the server-side hall model. */
export default function AiHall({ hall, onAction, onClose, lab = null, goal = null, startTab = 'shift' }) {
  const [selection, select] = useState(null)
  const [view, setView] = useState('walk')
  const [tab, setTab] = useState(startTab)
  const [carrying, setCarrying] = useState(null)
  const [tasksOpen, setTasksOpen] = useState(true)
  const [retry, setRetry] = useState(0)
  const [ar, setAr] = useState(false)
  const [deskOpen, setDeskOpen] = useState(false)
  const [session, setSession] = useState({ host: 'workstation', lines: ['Workstation ready. Type help.'], history: [] })
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState(false)
  const [low, setLow] = useState(() => readFlag(LOW_KEY))
  const [muted, setMuted] = useState(() => readFlag(MUTE_KEY))
  const fpsRef = useRef(null)
  const setFps = useCallback((n) => { if (fpsRef.current) fpsRef.current.textContent = n ? `· ${n} FPS` : '' }, [])
  const [area, setArea] = useState('entrance')
  const [hover, setHover] = useState('')
  const [locked, setLocked] = useState(false)
  const [riding, setRiding] = useState(false)
  const [acked, setAcked] = useState('')
  const [webgl] = useState(() => detectWebGL())
  const [headset, setHeadset] = useState(false)
  const vr = useRef({})
  const [audio] = useState(() => createHallAudio())
  const player = useRef(null)
  if (!player.current) player.current = startPose('entrance')
  player.current.badge = hall.badge
  const lift = useRef(null)
  const root = useRef(null)
  const { glGeneration, glLost, onContextLost, onContextRestored } = useGlRecovery()
  const busyRef = useRef(false)

  const say = useCallback((text, ok = true) => setNotice({ ok, text }), [])

  const act = useCallback(async (action, payload) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    const res = await onAction(action, payload)
    busyRef.current = false
    setBusy(false)
    if (res?.ok === false) { audio.play('denied'); say(res.error, false); return }
    if (action === 'aihall_part' || action === 'aihall_cable') audio.play('click')
    if (action === 'aihall_power') audio.play('beep')
    if (action === 'aihall_badge') audio.play('badge')
    if (res?.reward) audio.play(res.reward)
    // A drain typed for the learner by the panel answers with an empty shell message.
    say(res?.message || res?.output || (action === 'aihall_exec' ? 'Scheduler updated' : ''))
  }, [onAction, say, audio])
  const exec = useCallback(async (line, host) => {
    const res = await onAction('aihall_exec', { line, host })
    if (res?.reward) audio.play(res.reward)
    return res
  }, [onAction, audio])
  const save = useCallback((host, path, content) => onAction('aihall_write', { host, path, content }), [onAction])

  const goRoom = (room) => {
    if (ROOMS[room].secure && !hall.badge) {
      audio.play('denied')
      say('Access denied: sign in at reception and collect your badge first.', false)
      return
    }
    lift.current = null
    setRiding(false)
    setView('walk')
    setDeskOpen(false)
    Object.assign(player.current, startPose(room))
    setArea(areaAt(player.current.x, player.current.z, player.current.y))
  }
  // The 3D view calls these through a ref, so it need not re-render when the business changes.
  const latest = useRef({})
  latest.current = { hall, carrying }
  const onSceneSelect = useCallback((sel) => {
    if (sel.bay || sel.item) {
      const colo = latest.current.hall.colo
      const held = latest.current.carrying
      select(null)
      setView('walk')
      setTab('build')
      if (sel.bay && colo && !colo.racks[sel.bay] && colo.items.some((i) => i.item === 'rack')) act('aihall_build_rack', { bay: sel.bay })
      else if (sel.bay && colo?.racks[sel.bay] && held) { act('aihall_build_mount', { id: held, bay: sel.bay }); setCarrying(null) }
      return
    }
    if (sel.unit) { select(sel); setView('walk'); setTab('plant'); return }
    select(sel)
    // Clicking a closed device from across the room brings it out; parts and cables keep the current view.
    if (!sel.part && !sel.cable) setView((v) => (v === 'walk' ? 'service' : v))
    else if (sel.cable) setView((v) => (v === 'walk' ? 'rear' : v))
  }, [act])
  const openDesk = useCallback(() => { setDeskOpen(true); setView('walk') }, [])
  const closeDesk = useCallback(() => setDeskOpen(false), [])
  const onBadge = useCallback(() => { if (!hall.badge) act('aihall_badge', {}); else say('You already have your badge.') }, [hall.badge, act, say])
  const openStore = useCallback(() => { select(null); setView('walk'); setTab('store') }, [])
  const openCases = useCallback(() => { select(null); setView('walk'); setTab('store') }, [])
  const onExitFocus = useCallback(() => setView('walk'), [])
  const onLift = useCallback((level) => {
    const p = player.current
    if (lift.current || levelOf(p.y) === level) return
    Object.assign(p, { x: 13, z: -10.8, yaw: Math.PI / 2, pitch: 0 })
    lift.current = { from: p.y, to: level * FLOOR_H, t: 0 }
    setRiding(true)
    audio.play('lift')
  }, [audio])
  const onLiftDone = useCallback(() => { setRiding(false); audio.play('lift') }, [audio])
  const onStep = useCallback(() => audio.play('step'), [audio])
  const onDoor = useCallback((kind) => {
    audio.play(kind)
    if (kind === 'denied') say('Locked door: collect your badge at reception.', false)
  }, [audio, say])

  const toggleLow = () => setLow((v) => { writeFlag(LOW_KEY, !v); return !v })
  const toggleMuted = () => setMuted((v) => { writeFlag(MUTE_KEY, !v); return !v })
  const fullScreen = () => {
    if (document.fullscreenElement) document.exitFullscreen?.()
    else root.current?.requestFullscreen?.()?.catch?.(() => say('Full screen is not available here.', false))
  }

  useEffect(() => {
    if (!notice?.text) return undefined
    const t = setTimeout(() => setNotice(null), 6000)
    return () => clearTimeout(t)
  }, [notice])

  // Sound starts with the first gesture (autoplay rules) and stops when the hall closes.
  useEffect(() => {
    const start = () => audio.start()
    window.addEventListener('pointerdown', start)
    window.addEventListener('keydown', start)
    return () => {
      window.removeEventListener('pointerdown', start)
      window.removeEventListener('keydown', start)
      audio.close()
    }
  }, [audio])
  useEffect(() => { audio.setMuted(muted) }, [audio, muted])
  useEffect(() => { audio.setArea(area) }, [audio, area])
  useEffect(() => {
    const update = () => audio.setServers?.(serverSound(hall, player.current, deviceCenter))
    update()
    const t = setInterval(update, 400)
    return () => clearInterval(t)
  }, [audio, hall])

  const alarmKey = hall.issues.map((i) => `${i.device}:${i.text}`).join('|')
  const critical = hall.issues.some((i) => i.severity === 'critical')
  const sounding = hall.issues.length > 0 && acked !== alarmKey && ON_FLOOR.includes(area)
  useEffect(() => {
    if (!sounding) return undefined
    const beep = () => audio.play(critical ? 'critical' : 'warning')
    beep()
    const t = setInterval(beep, critical ? 4500 : 9000)
    return () => clearInterval(t)
  }, [sounding, critical, audio])

  // Deliveries, batteries, heat and billing are timed on the server: ask again while any of them is running.
  const inTransit = Boolean(hall.ticking || hall.colo?.busy || hall.tickets.some((t) => t.status === 'shipped' || t.status === 'triage'))
  useEffect(() => {
    if (!inTransit) return undefined
    const t = setInterval(() => { if (!busyRef.current) onAction('aihall_tick', {}) }, 3000)
    return () => clearInterval(t)
  }, [inTransit, onAction])
  const waiting = hall.tickets.filter((t) => t.status === 'at-dock').length
  useEffect(() => { if (waiting) { audio.play('beep'); say('Delivery at the loading dock.') } }, [waiting, audio, say])

  useEffect(() => {
    const onLock = () => setLocked(Boolean(document.pointerLockElement))
    document.addEventListener('pointerlockchange', onLock)
    return () => document.removeEventListener('pointerlockchange', onLock)
  }, [])

  // The button only appears when the browser reports a headset it can drive.
  useEffect(() => {
    let open = true
    vrSupported().then((ok) => { if (open) setHeadset(ok) })
    arSupported().then((ok) => { if (open) setAr(ok) })
    return () => { open = false }
  }, [])
  const enterVr = () => Promise.resolve(vr.current.enter?.()).catch(() => say('The headset session could not start.', false))
  const enterAr = () => Promise.resolve(vr.current.enter?.('immersive-ar')).catch(() => say('The AR session could not start.', false))

  const device = hall.devices.find((d) => d.id === selection?.device)
  const level = levelOf(player.current.y)

  return (
    <div className="aih-root" ref={root}>
      <header className="aih-bar">
        <button type="button" onClick={onClose}>&larr; Back to console</button>
        <strong>AI Datacenter</strong>
        <nav aria-label="Rooms">
          {Object.entries(ROOMS).map(([id, r]) => (
            <button type="button" key={id} onClick={() => goRoom(id)} className={r.secure && !hall.badge ? 'locked' : ''}>{r.label}</button>
          ))}
        </nav>
        <button type="button" onClick={openDesk}>Open workstation</button>
        <button type="button" aria-pressed={!muted} onClick={toggleMuted}>Sound {muted ? 'off' : 'on'}</button>
        <button type="button" onClick={fullScreen}>Full screen</button>
        <button type="button" aria-pressed={low} onClick={toggleLow}>Low graphics</button>
        {headset && webgl.ok && <button type="button" onClick={enterVr}>Enter VR (experimental)</button>}
        {ar && webgl.ok && <button type="button" onClick={enterAr}>Enter AR (experimental)</button>}
      </header>
      <div className="aih-main">
        <div className="aih-view" onContextMenu={(e) => e.preventDefault()}>
          {!webgl.ok ? (
            <div className="aih-fallback">3D is not available on this device. Everything can still be done from the panel on the right.</div>
          ) : glLost === 'failed' ? (
            <div className="aih-fallback" role="alert">The graphics device keeps resetting. Your lab is safe: carry on from the panel on the right.</div>
          ) : (
            <SceneBoundary key={retry} onRetry={() => setRetry((n) => n + 1)}>
              <Suspense fallback={<div className="aih-fallback">Loading the building…</div>}>
                <LazyScene hall={hall} player={player} lift={lift} selection={selection} view={view} low={low}
                  walking={!deskOpen} glKey={glGeneration} onSelect={onSceneSelect} onExitFocus={onExitFocus}
                  onBadge={onBadge} onDesk={openDesk} onStore={openStore} onTickets={openCases} onLift={onLift}
                  onLiftDone={onLiftDone} onPlace={setArea} onHover={setHover} onStep={onStep} onDoor={onDoor}
                  onContextLost={onContextLost} onContextRestored={onContextRestored} onFps={setFps} vr={vr}
                  carrying={hall.colo?.items.find((i) => i.id === carrying) || null} onAct={act} />
              </Suspense>
            </SceneBoundary>
          )}
          {glLost === 'restoring' && <div className="aih-overlay-note" role="status">The graphics device was reset. Restoring the building…</div>}
          <div className="aih-hud" data-testid="aih-hud">
            <b>Floor {level + 1} · {AREA_LABEL[area]}</b>
            <span>Badge {hall.badge ? 'issued' : 'not issued'} · ESD {hall.esd ? 'on' : 'off'}</span>
            <span className="aih-coins" data-testid="aih-score">● {hall.score} points{hall.colo ? ` · ${hall.colo.coins} coins` : ''}</span>
            {hall.power_source && hall.power_source !== 'utility' && <span className="aih-error">Power from {hall.power_source} · battery {hall.battery_s} s</span>}
            {hall.issues.length > 0 && (
              <span className={`aih-alarm ${critical ? 'critical' : ''}`}>
                {hall.issues.length} alarm{hall.issues.length > 1 ? 's' : ''}
                {acked !== alarmKey && <button type="button" onClick={() => { setAcked(alarmKey); audio.play('ack') }}>Silence</button>}
              </span>
            )}
          </div>
          <MiniMap player={player} />
          {carrying != null && <div className="aih-carry" role="status">Carrying {hall.colo?.items.find((i) => i.id === carrying)?.name} · click a rack to fit it</div>}
          {lab && (
            <div className="aih-tasks">
              {tasksOpen
                ? <SimLabTasksPanel lab={lab} title={goal?.title} testPrefix="dc" accent="#c2410c" border="#e7d5c8" ink="#1c1917" onCollapse={() => setTasksOpen(false)} />
                : <button type="button" onClick={() => setTasksOpen(true)}>Lab tasks {lab.done}/{lab.total}</button>}
            </div>
          )}
          {locked && <div className="aih-crosshair" aria-hidden="true" />}
          {hover && !deskOpen && <div className="aih-target">{locked ? 'E / click · ' : ''}{hover}</div>}
          {riding && <div className="aih-overlay-note" role="status">Lift moving…</div>}
          <div className="aih-help">
            WASD walk · click to look (Esc frees the mouse) · E use · Shift run <span data-testid="aih-fps" ref={fpsRef} />
          </div>
          {notice?.text && <div className={`aih-notice ${notice.ok ? '' : 'bad'}`} role="status">{notice.text}</div>}
          {deskOpen && <Workstation hall={hall} exec={exec} save={save} act={act} busy={busy} session={session} setSession={setSession} onClose={closeDesk} />}
        </div>
        <aside className="aih-panel">
          {!hall.badge && (
            <div className="aih-selected">
              You are outside. Walk in through the glass doors and click the reception desk.
              <div className="aih-row"><button type="button" disabled={busy} onClick={onBadge}>Sign in and collect badge</button></div>
            </div>
          )}
          {device
            ? <DeviceDetail hall={hall} device={device} selection={selection} select={select} view={view} setView={setView} act={act} busy={busy} />
            : <Overview hall={hall} tab={tab} setTab={setTab} select={select} setView={setView} act={act} busy={busy} selection={selection}
                carrying={carrying} setCarrying={setCarrying} />}
          <p className="aih-hint">Training simulation with generic hardware and a simplified shell, BMC and vendor process. Nothing here talks to real equipment{lab ? ', and this lab is graded on the hall\'s state.' : '. Labs named "AI hall" are graded here.'}</p>
        </aside>
      </div>
    </div>
  )
}
