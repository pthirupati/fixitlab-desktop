/* eslint-disable react/no-unknown-property -- R3F JSX props (position, args, metalness, ...) */
/**
 * Open-chassis server view: a second, self-contained R3F canvas (modal) so server internals can be inspected
 * and serviced without touching the hall scene, its Rapier physics or its bounds-tree. Every part and LED is derived
 * from the backend server record through dcChassisModel (nothing here invents state), every action goes through
 * the existing datacenterApi methods, and the crash-cart monitor prints backend BIOS/BMC state only.
 *
 * Not included: WebXR. It needs a headset to verify and the hall scene (Rapier + pointer lock) is not XR-ready,
 * so it is deliberately left out rather than shipped untested.
 */
import { Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import './dcChassis.css'
import { datacenterApi } from '../../api/datacenter'
import { guardEmptyMeshes } from './bvhGuard'
import usePageHidden from './usePageHidden'
import {
  buildChassis, coverAction, crashCartScreen, partActions, runChassisAction,
} from './dcChassisModel'

const LED_COLORS = { green: '#34d399', amber: '#f59e0b', off: '#334155' }

/** One status LED. Fault = blinking amber, warning = solid amber, healthy = green (blinking with activity). */
export function PartLed({ led, position, size = 0.045 }) {
  const mat = useRef()
  useFrame(({ clock }) => {
    const m = mat.current
    if (!m) return
    const on = led.mode === 'blink' ? (Math.sin(clock.elapsedTime * (led.color === 'amber' ? 9 : 14)) > 0) : true
    const c = LED_COLORS[led.color] || LED_COLORS.off
    m.color.set(c)
    m.emissive.set(led.color === 'off' ? '#000000' : c)
    m.emissiveIntensity = led.color === 'off' ? 0 : on ? 1.4 : 0.12
  })
  return (
    <mesh position={position} userData={{ led: `${led.color}-${led.mode}` }}>
      <sphereGeometry args={[size, 12, 12]} />
      <meshStandardMaterial ref={mat} toneMapped={false} />
    </mesh>
  )
}

const bodyColor = (p) => (p.severity >= 2 ? '#7f1d1d' : p.severity === 1 ? '#78350f' : null)

function Selectable({ part, selected, onSelect, position, children, hit }) {
  const [hover, setHover] = useState(false)
  return (
    <group
      position={position}
      userData={{ partId: part.id, kind: part.kind }}
      onClick={(e) => { e.stopPropagation(); onSelect?.(part.id) }}
      onPointerOver={(e) => { e.stopPropagation(); setHover(true); document.body.style.cursor = 'pointer' }}
      onPointerOut={() => { setHover(false); document.body.style.cursor = 'default' }}
    >
      {children}
      {(selected || hover) && (
        <mesh position={[0, 0, 0]}>
          <boxGeometry args={hit} />
          <meshBasicMaterial color={selected ? '#38bdf8' : '#94a3b8'} wireframe />
        </mesh>
      )}
    </group>
  )
}

function Fan({ part, powered }) {
  const rotor = useRef()
  useFrame((_, dt) => {
    if (rotor.current && powered && part.severity < 2) rotor.current.rotation.z += Math.min(dt, 0.1) * (part.severity ? 4 : 18)
  })
  return (
    <group>
      <mesh>
        <boxGeometry args={[0.46, 0.46, 0.2]} />
        <meshStandardMaterial color={bodyColor(part) || '#1e293b'} metalness={0.4} roughness={0.5} />
      </mesh>
      <group ref={rotor} position={[0, 0, 0.11]}>
        {[0, 1, 2, 3, 4].map((i) => (
          <mesh key={i} rotation={[0, 0, (i * Math.PI * 2) / 5]} position={[0, 0, 0]}>
            <boxGeometry args={[0.36, 0.07, 0.02]} />
            <meshStandardMaterial color="#94a3b8" />
          </mesh>
        ))}
      </group>
    </group>
  )
}

/** Scene content. Layout (x across, z front(+)->rear(-), y up): drive bays + fans at the front, CPUs and DIMM
 *  banks in the middle, PCIe cards, PSUs and cable ports at the rear. */
export function ChassisScene({ chassis, selectedId, onSelect }) {
  const root = useRef()
  const lid = useRef()
  const { parts, powered, coverOpen } = chassis
  useEffect(() => { guardEmptyMeshes(root.current) }, [parts.length])
  useFrame((_, dt) => {
    if (!lid.current) return
    const target = coverOpen ? 3.2 : 0.62
    lid.current.position.y += (target - lid.current.position.y) * Math.min(1, dt * 5)
    lid.current.material.opacity += ((coverOpen ? 0.1 : 1) - lid.current.material.opacity) * Math.min(1, dt * 6)
  })
  const sel = (p) => selectedId === p.id
  const drives = parts.filter((p) => p.kind === 'drive')
  const fans = parts.filter((p) => p.kind === 'fan')
  const cpus = parts.filter((p) => p.kind === 'cpu')
  const dimms = parts.filter((p) => p.kind === 'dimm')
  const pcie = parts.filter((p) => p.pcie)
  const psus = parts.filter((p) => p.kind === 'psu')
  const cables = parts.filter((p) => p.kind === 'cable')
  const cpuZ = (i) => 0.55 - i * 1.35
  return (
    <group ref={root}>
      <ambientLight intensity={1.6} />
      <directionalLight position={[3, 6, 4]} intensity={1.3} />
      <pointLight position={[0, 2, 0]} intensity={0.8} />
      {/* chassis tray + PCB */}
      <mesh position={[0, -0.05, 0]}>
        <boxGeometry args={[3.4, 0.1, 5.4]} />
        <meshStandardMaterial color="#334155" metalness={0.5} roughness={0.5} />
      </mesh>
      <mesh position={[0, 0.02, -0.2]}>
        <boxGeometry args={[3.0, 0.04, 3.4]} />
        <meshStandardMaterial color="#14532d" roughness={0.7} />
      </mesh>
      {/* walls */}
      {[-1.7, 1.7].map((x) => (
        <mesh key={x} position={[x, 0.28, 0]}>
          <boxGeometry args={[0.05, 0.56, 5.4]} />
          <meshStandardMaterial color="#475569" metalness={0.6} roughness={0.4} />
        </mesh>
      ))}

      {drives.map((p, i) => (
        <Selectable key={p.id} part={p} selected={sel(p)} onSelect={onSelect} position={[-1.2 + i * 0.62, 0.22, 2.35]} hit={[0.56, 0.36, 0.7]}>
          <mesh>
            <boxGeometry args={[0.5, 0.3, 0.62]} />
            <meshStandardMaterial color={bodyColor(p) || '#1e293b'} metalness={0.4} roughness={0.35} />
          </mesh>
          <PartLed led={p.led} position={[0.17, 0.1, 0.33]} />
        </Selectable>
      ))}
      {/* Internals exist in the scene only while the cover is open: under a closed lid they are neither visible nor
          pickable (an invisible three.js object is still raycast), matching the physical chassis. */}
      {coverOpen && (
        <>
      {fans.map((p, i) => (
        <Selectable key={p.id} part={p} selected={sel(p)} onSelect={onSelect} position={[-1.35 + i * 0.54, 0.26, 1.7]} hit={[0.5, 0.5, 0.26]}>
          <Fan part={p} powered={powered} />
          <PartLed led={p.led} position={[0, -0.3, 0.12]} size={0.035} />
        </Selectable>
      ))}
      {cpus.map((p, i) => (
        <Selectable key={p.id} part={p} selected={sel(p)} onSelect={onSelect} position={[0, 0.1, cpuZ(i)]} hit={[0.8, p.heatsink ? 0.6 : 0.2, 0.8]}>
          <mesh>
            <boxGeometry args={[0.7, 0.1, 0.7]} />
            <meshStandardMaterial color={p.populated ? '#b45309' : '#1f2937'} metalness={0.4} />
          </mesh>
          {p.populated && p.heatsink && (
            <mesh position={[0, 0.25, 0]}>
              <boxGeometry args={[0.66, 0.4, 0.66]} />
              <meshStandardMaterial color={bodyColor(p) || '#94a3b8'} metalness={0.8} roughness={0.35} />
            </mesh>
          )}
          <PartLed led={p.led} position={[0.28, 0.07, 0.4]} />
        </Selectable>
      ))}
      {dimms.map((p, n) => {
        const cpuIdx = Math.floor(n / 8)
        const i = n % 8
        const side = i % 2 ? 1 : -1
        const row = Math.floor(i / 2)
        return (
          <Selectable key={p.id} part={p} selected={sel(p)} onSelect={onSelect}
            position={[side * 0.78, 0.2, cpuZ(Math.min(cpuIdx, 1)) + (row - 1.5) * 0.19]} hit={[0.14, 0.42, 0.17]}>
            <mesh>
              <boxGeometry args={[0.07, p.populated ? 0.36 : 0.05, 0.12]} />
              <meshStandardMaterial color={bodyColor(p) || (p.populated ? '#1d4ed8' : '#111827')} roughness={0.5} />
            </mesh>
            <PartLed led={p.led} position={[0, p.populated ? 0.2 : 0.05, 0]} size={0.028} />
            {/* open latch clips when unseated */}
            {p.populated && p.clipsLocked === false && (
              <mesh position={[0, 0.2, 0.09]} rotation={[0.6, 0, 0]}>
                <boxGeometry args={[0.05, 0.1, 0.02]} />
                <meshStandardMaterial color="#fde047" />
              </mesh>
            )}
          </Selectable>
        )
      })}
      {pcie.map((p, i) => (
        <Selectable key={p.id} part={p} selected={sel(p)} onSelect={onSelect} position={[-1.2 + i * 0.55, 0.2, -1.55]} hit={[0.5, 0.55, p.kind === 'gpu' ? 1.3 : 0.8]}>
          <mesh>
            <boxGeometry args={[p.populated ? 0.42 : 0.1, p.populated ? 0.36 : 0.05, p.kind === 'gpu' ? 1.2 : p.populated ? 0.7 : 0.7]} />
            <meshStandardMaterial color={bodyColor(p) || (p.kind === 'gpu' ? '#166534' : p.populated ? '#334155' : '#0b1220')} metalness={0.5} roughness={0.4} />
          </mesh>
          <PartLed led={p.led} position={[0.12, 0.2, p.kind === 'gpu' ? 0.5 : 0.28]} size={0.035} />
        </Selectable>
      ))}
        </>
      )}
      {psus.map((p, i) => (
        <Selectable key={p.id} part={p} selected={sel(p)} onSelect={onSelect} position={[i === 0 ? -1.15 : 1.15, 0.22, -2.3]} hit={[0.95, 0.5, 0.6]}>
          <mesh>
            <boxGeometry args={[0.85, 0.4, 0.5]} />
            <meshStandardMaterial color={bodyColor(p) || '#1e293b'} metalness={0.5} roughness={0.4} />
          </mesh>
          <PartLed led={p.led} position={[0.3, 0.12, -0.27]} />
          {/* power cord: plugged = runs rearward; unplugged = lies detached in front of the socket */}
          <mesh position={p.corded ? [0, 0, -0.55] : [0.2, -0.12, -0.85]} rotation={p.corded ? [Math.PI / 2, 0, 0] : [Math.PI / 2, 0, 0.6]}>
            <cylinderGeometry args={[0.04, 0.04, p.corded ? 0.6 : 0.5, 10]} />
            <meshStandardMaterial color={p.corded ? '#0f172a' : '#92400e'} />
          </mesh>
        </Selectable>
      ))}
      {cables.map((p, i) => {
        const seated = p.severity === 0
        return (
          <Selectable key={p.id} part={p} selected={sel(p)} onSelect={onSelect}
            position={[-0.35 + i * 0.35, 0.18, seated ? -2.62 : -2.95]} hit={[0.3, 0.3, 0.5]}>
            <mesh>
              <boxGeometry args={[0.18, 0.12, 0.28]} />
              <meshStandardMaterial color={p.severity >= 2 ? '#7f1d1d' : p.cableType === 'fiber' ? '#fde047' : '#e2e8f0'} metalness={0.4} />
            </mesh>
            <mesh position={[0, 0, -0.3]} rotation={[Math.PI / 2, 0, seated ? 0 : 0.5]}>
              <cylinderGeometry args={[0.03, 0.03, 0.5, 8]} />
              <meshStandardMaterial color="#38bdf8" />
            </mesh>
            <PartLed led={p.led} position={[0, 0.1, 0.16]} size={0.03} />
          </Selectable>
        )
      })}

      {/* Cover: opaque when closed (the internals are genuinely hidden), lifted and ghosted when open. */}
      <mesh ref={lid} position={[0, 0.62, -0.2]} raycast={() => {}}>
        <boxGeometry args={[3.4, 0.06, 3.9]} />
        <meshStandardMaterial color="#64748b" transparent opacity={1} metalness={0.7} roughness={0.35} depthWrite={false} />
      </mesh>
    </group>
  )
}

export const CAMERA_VIEWS = {
  iso: [0, 4.6, 6.2], top: [0, 8.2, 0.01], front: [0, 1.4, 7.4], rear: [0, 1.8, -7.4],
}

/** Moves the orbit camera to a named preset (the part list works without it; this is for orientation). */
function CameraRig({ view }) {
  const { camera, controls } = useThree()
  useEffect(() => {
    const pos = CAMERA_VIEWS[view] || CAMERA_VIEWS.iso
    camera.position.set(...pos)
    camera.lookAt(0, 0.2, 0)
    controls?.target?.set(0, 0.2, 0)
    controls?.update?.()
  }, [view, camera, controls])
  return null
}

/** Crash-cart monitor: backend BIOS/BMC text only. */
export function CrashCartMonitor({ server, consoleState, busy, onRunPost, onSetup, onKvm, onClose }) {
  const lines = useMemo(() => crashCartScreen(server, consoleState), [server, consoleState])
  const setupOpen = !!server?.bios?.setup_open
  return (
    <div className="dc-chassis-cart" data-testid="crash-cart">
      <div className="dc-chassis-cart-bar">
        <span>Crash cart - {server?.hostname || server?.id}</span>
        <button type="button" onClick={onClose} aria-label="Close crash cart">x</button>
      </div>
      <pre className="dc-chassis-cart-screen" data-testid="crash-cart-screen">
        {lines.map((l, i) => <span key={i} className={`dc-cc-${l.t}`}>{l.s}{'\n'}</span>)}
      </pre>
      <div className="dc-chassis-cart-actions">
        <button type="button" disabled={busy || server?.power_state !== 'on'} onClick={onRunPost}>Run POST</button>
        <button type="button" disabled={busy || server?.power_state !== 'on'} onClick={onSetup}>{setupOpen ? 'Exit BIOS setup' : 'Enter BIOS setup (F2)'}</button>
        <button type="button" disabled={busy} onClick={onKvm}>Attach KVM console</button>
      </div>
      <div className="dc-chassis-cart-note">Text comes from the simulator's BIOS/BMC state; it is not a hardware console.</div>
    </div>
  )
}

export function ChassisPanel({ chassis, selectedId, onSelect, busy, onAction, lastResult }) {
  const part = chassis.parts.find((p) => p.id === selectedId) || null
  const actions = partActions(part, chassis)
  const cover = coverAction(chassis)
  return (
    <aside className="dc-chassis-panel" data-testid="chassis-panel">
      <button type="button" disabled={busy} data-testid="cover-toggle" className="dc-chassis-btn" onClick={() => onAction(cover)}>
        {cover.label}
      </button>
      <div className="dc-chassis-hint">
        Power: {chassis.powered ? 'on' : 'off'} - cover {chassis.coverOpen ? 'open' : 'closed (internals hidden)'}
      </div>
      <ul className="dc-chassis-list">
        {chassis.parts.map((p) => (
          <li key={p.id}>
            <button type="button" data-testid={`part-${p.id}`} data-led={`${p.led.color}-${p.led.mode}`}
              className={`dc-chassis-item${selectedId === p.id ? ' sel' : ''}`} onClick={() => onSelect(p.id)}>
              <i className={`dc-led dc-led-${p.led.color} dc-led-${p.led.mode}`} />
              <span>{p.kind.toUpperCase()} {p.label}</span>
              <em>{p.status}</em>
            </button>
          </li>
        ))}
      </ul>
      {part && (
        <div className="dc-chassis-detail" data-testid="part-detail">
          <strong>{part.kind.toUpperCase()} {part.label}</strong>
          <div>{part.detail}</div>
          {part.note && <div className="dc-chassis-note">{part.note}</div>}
          {actions.map((a) => (
            <div key={a.id}>
              <button type="button" data-testid={`act-${a.id}`} disabled={busy || !a.enabled}
                className={`dc-chassis-btn${a.danger ? ' danger' : ''}`} title={a.reason || a.hint || ''} onClick={() => onAction(a)}>
                {a.label}
              </button>
              {a.reason && <small className="dc-chassis-note"> {a.reason}</small>}
              {!a.reason && a.hint && <small className="dc-chassis-hint"> {a.hint}</small>}
            </div>
          ))}
        </div>
      )}
      {lastResult && <div className="dc-chassis-result" role="status" data-testid="chassis-result">{lastResult}</div>}
    </aside>
  )
}

/** Modal container. `server` is the LIVE record from the parent's polled state, so every action's effect shows up
 *  in the 3D parts/LEDs after the parent refreshes. `onRun(fn, okMsg, assetId)` is the parent's doAction. */
export default function DcServerChassis3D({
  server, sessionId, consoleState = null, busy = false, onRun, onClose, api = datacenterApi, webglOk = true,
}) {
  const [selectedId, setSelectedId] = useState(null)
  const [cartOpen, setCartOpen] = useState(false)
  const [view, setView] = useState('iso')
  const [lastResult, setLastResult] = useState('')
  const pageHidden = usePageHidden()
  const chassis = useMemo(() => buildChassis(server), [server])
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  const run = (fn, msg) => {
    if (onRun) return onRun(fn, msg, server?.id)
    return fn()
  }
  const onAction = (action) => {
    setLastResult(`${action.label}...`)
    const p = run(() => runChassisAction(api, sessionId, action).then((r) => {
      setLastResult(r?.ok === false ? `Refused: ${r.error}` : `${action.label}: ${r?.message || 'done'}`)
      return r
    }, (err) => { setLastResult(`Error: ${err?.message || err}`); throw err }), action.label)
    return p
  }
  const doBios = (method, label) => run(() => api[method](sessionId, server.id).then((r) => { setLastResult(r?.ok === false ? `Refused: ${r.error}` : `${label}: ${r?.message || 'done'}`); return r }), label)
  return (
    <div className="dc-chassis-modal" role="dialog" aria-label={`Open chassis ${server?.hostname || ''}`} data-testid="chassis-modal">
      <div className="dc-chassis-head">
        <strong>{server?.hostname || server?.id}</strong>
        <span>{server?.vendor} {server?.model} - U{server?.u_slot}</span>
        {Object.keys(CAMERA_VIEWS).map((v) => (
          <button key={v} type="button" data-testid={`view-${v}`} className="dc-chassis-btn" onClick={() => setView(v)}>{v}</button>
        ))}
        <button type="button" data-testid="cart-toggle" className="dc-chassis-btn" onClick={() => setCartOpen((v) => !v)}>
          {cartOpen ? 'Hide crash cart' : 'Crash cart'}
        </button>
        <button type="button" data-testid="chassis-close" className="dc-chassis-btn" onClick={onClose}>Close</button>
      </div>
      <div className="dc-chassis-body">
        <div className="dc-chassis-canvas" data-testid="chassis-canvas">
          {webglOk ? (
            <Canvas frameloop={pageHidden ? 'never' : 'always'} camera={{ position: [0, 4.6, 6.2], fov: 45 }} dpr={[1, 1.5]} gl={{ antialias: true, preserveDrawingBuffer: true }}>
              <color attach="background" args={['#0b1220']} />
              <Suspense fallback={null}>
                <ChassisScene chassis={chassis} selectedId={selectedId} onSelect={setSelectedId} />
              </Suspense>
              <OrbitControls makeDefault target={[0, 0.2, 0]} maxPolarAngle={Math.PI / 2.05} minDistance={3} maxDistance={14} />
              <CameraRig view={view} />
            </Canvas>
          ) : (
            <div className="dc-chassis-hint" style={{ padding: 16 }}>WebGL unavailable - use the part list on the right (same actions).</div>
          )}
          {cartOpen && (
            <CrashCartMonitor
              server={server}
              consoleState={consoleState}
              busy={busy}
              onClose={() => setCartOpen(false)}
              onRunPost={() => doBios('biosRunPost', 'POST')}
              onSetup={() => doBios(server?.bios?.setup_open ? 'biosExitSetup' : 'biosEnterSetup', 'BIOS setup')}
              onKvm={() => doBios('bmcOpenKvm', 'KVM')}
            />
          )}
        </div>
        <ChassisPanel chassis={chassis} selectedId={selectedId} onSelect={setSelectedId} busy={busy} onAction={onAction} lastResult={lastResult} />
      </div>
    </div>
  )
}
