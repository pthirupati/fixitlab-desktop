/* eslint-disable react/no-unknown-property -- react-three-fiber elements */
// Canvas, first-person walker, doors and interaction of the AI datacenter.
import { memo, useEffect, useMemo, useRef } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { ContextWatch } from './glRecovery'
import { applyLook, isTypingTarget } from './hallControls'
import { Box, usable } from './aiHallKit'
import usePageHidden from './usePageHidden'
import { Core, Level, Outside } from './aiHallBuilding'
import { Detail, Reflections } from './aiHallDetail'
import { VrMenu, VrRig } from './aiHallVR'
import { Cables, Devices, Leds, Plant, Racks, ServiceLift } from './aiHallDevices'
import { DOORS, EYE, FLOOR_H, LIFT, areaAt, inspectPose, levelOf, walkStep } from './aiHallLayout'

const LOOK = { sensitivity: 0.0042, yScale: 1, invertY: false }
const LOCKED_LOOK = { sensitivity: 0.0022, yScale: 1, invertY: false }
const CLICK_SLOP = 5
const REACH = 6
const MOVE_KEYS = ['KeyW', 'KeyA', 'KeyS', 'KeyD', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']

/** Nearest usable thing along the ray; a wall or cabinet in front of it blocks the way. */
export function pickTarget(raycaster, scene) {
  for (const hit of raycaster.intersectObjects(scene.children, true)) {
    let node = hit.object
    let seen = true
    for (let n = node; n; n = n.parent) if (!n.visible) seen = false
    if (!seen || hit.object.material?.opacity < 0.5) continue
    for (; node; node = node.parent) if (node.userData?.act) return { ...node.userData, distance: hit.distance }
    return null
  }
  return null
}

/** Walking, looking, using. The pose lives in `player` so the HUD and map can read it. */
function Rig({ player, focus, walking, lift, onExitFocus, onPlace, onHover, onStep, onLiftDone }) {
  const gl = useThree((s) => s.gl)
  const camera = useThree((s) => s.camera)
  const scene = useThree((s) => s.scene)
  const keys = useRef(new Set())
  const props = useRef({})
  props.current = { focus, walking, onExitFocus, onHover }
  const look = useMemo(() => new THREE.Vector3(), [])
  const goal = useMemo(() => new THREE.Vector3(), [])
  const ray = useMemo(() => new THREE.Raycaster(), [])
  const mouse = useMemo(() => new THREE.Vector2(), [])
  const state = useRef({ place: '', hover: '', nextHover: 0, stride: 0 })
  const locked = () => document.pointerLockElement === gl.domElement

  const target = () => {
    ray.setFromCamera(locked() ? new THREE.Vector2(0, 0) : mouse, camera)
    ray.far = REACH
    return pickTarget(ray, scene)
  }

  useEffect(() => {
    const el = gl.domElement
    let last = null
    let travelled = 0
    const point = (e) => {
      const r = el.getBoundingClientRect()
      mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1)
    }
    const down = (e) => { if (e.button === 0 || e.button === 2) { last = [e.clientX, e.clientY]; travelled = 0 } }
    const move = (e) => {
      if (document.pointerLockElement === el) {
        if (props.current.walking) Object.assign(player.current, applyLook(player.current, e.movementX, e.movementY, LOCKED_LOOK))
        return
      }
      point(e)
      if (!last || props.current.focus) return
      travelled += Math.abs(e.clientX - last[0]) + Math.abs(e.clientY - last[1])
      Object.assign(player.current, applyLook(player.current, -(e.clientX - last[0]), -(e.clientY - last[1]), LOOK))
      last = [e.clientX, e.clientY]
    }
    const interact = () => {
      const hit = target()
      hit?.act?.()
      return Boolean(hit)
    }
    const up = (e) => {
      const click = last && e.button === 0 && e.target === el && travelled <= CLICK_SLOP
      last = null
      if (!click) return
      if (document.pointerLockElement !== el) point(e)
      // Clicking something uses it; clicking empty space captures the mouse to look around.
      if (!interact() && !props.current.focus && document.pointerLockElement !== el) {
        try { el.requestPointerLock?.()?.catch?.(() => {}) } catch { /* drag-to-look still works */ }
      }
    }
    const kd = (e) => {
      if (isTypingTarget(e.target) || e.metaKey || e.ctrlKey || !props.current.walking) return
      if (e.code === 'KeyE' && !e.repeat) { interact(); return }
      if (MOVE_KEYS.includes(e.code)) {
        e.preventDefault()
        if (props.current.focus) props.current.onExitFocus() // walking away always leaves the close-up
      }
      keys.current.add(e.code)
    }
    const ku = (e) => keys.current.delete(e.code)
    const blur = () => { keys.current.clear(); last = null }
    el.addEventListener('pointerdown', down)
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('keydown', kd)
    window.addEventListener('keyup', ku)
    window.addEventListener('blur', blur)
    return () => {
      if (document.pointerLockElement === el) document.exitPointerLock?.()
      el.removeEventListener('pointerdown', down)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('keydown', kd)
      window.removeEventListener('keyup', ku)
      window.removeEventListener('blur', blur)
    }
  }, [gl]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!walking && document.pointerLockElement === gl.domElement) document.exitPointerLock?.()
    if (!walking) keys.current.clear()
  }, [walking, gl])

  useFrame(({ clock }, rawDt) => {
    const dt = Math.min(rawDt, 0.1)
    const p = player.current
    const s = state.current
    let bob = 0
    if (lift.current) {
      const l = lift.current
      l.t = Math.min(1, l.t + dt / 3)
      p.y = l.from + (l.to - l.from) * (l.t * l.t * (3 - 2 * l.t))
      if (l.t >= 1) { lift.current = null; onLiftDone() }
    } else if (walking && !focus) {
      const k = keys.current
      const fwd = (k.has('KeyW') || k.has('ArrowUp') ? 1 : 0) - (k.has('KeyS') || k.has('ArrowDown') ? 1 : 0)
      const side = (k.has('KeyD') ? 1 : 0) - (k.has('KeyA') ? 1 : 0)
      p.yaw += ((k.has('ArrowLeft') ? 1 : 0) - (k.has('ArrowRight') ? 1 : 0)) * dt * 2
      if (fwd || side) {
        const run = k.has('ShiftLeft') || k.has('ShiftRight')
        const speed = (run ? 4.2 : 2.2) * dt / Math.hypot(fwd, side)
        const sin = Math.sin(p.yaw)
        const cos = Math.cos(p.yaw)
        const next = walkStep(p, (-sin * fwd + cos * side) * speed, (-cos * fwd - sin * side) * speed, p.badge)
        const moved = Math.hypot(next.x - p.x, next.z - p.z)
        Object.assign(p, next)
        const before = Math.floor(s.stride / 0.75)
        s.stride += moved
        if (Math.floor(s.stride / 0.75) !== before) onStep()
        bob = Math.sin((s.stride / 0.75) * Math.PI * 2) * 0.022
      }
    }
    if (gl.xr?.isPresenting) {
      // The headset drives the camera (see VrRig).
    } else if (focus) {
      camera.position.lerp(goal.fromArray(focus.pos), 1 - Math.exp(-dt * 8))
      camera.lookAt(look.fromArray(focus.look))
    } else {
      camera.position.set(p.x, p.y + EYE + bob, p.z)
      camera.rotation.set(p.pitch, p.yaw, 0, 'YXZ')
    }
    const place = areaAt(p.x, p.z, p.y)
    if (place !== s.place) { s.place = place; onPlace(place) }
    if (clock.elapsedTime >= s.nextHover) {
      s.nextHover = clock.elapsedTime + 0.15
      const label = walking ? target()?.label || '' : ''
      if (label !== s.hover) { s.hover = label; onHover(label) }
    }
  })
  return null
}

/** Sliding doors open as you approach; badge doors only once the badge is issued. */
function Door({ door, player, badge, onDoor }) {
  const left = useRef(null)
  const right = useRef(null)
  const state = useRef({ open: 0, near: false })
  const y = door.level * FLOOR_H
  useFrame((_, dt) => {
    const p = player.current
    const s = state.current
    const near = levelOf(p.y) === door.level && Math.hypot(p.x - door.x, p.z - door.z) < 2.1
    const allowed = badge || !door.badge
    if (near !== s.near) { s.near = near; if (near) onDoor(allowed ? 'door' : 'denied') }
    const want = near && allowed ? 1 : 0
    s.open += Math.sign(want - s.open) * Math.min(Math.abs(want - s.open), dt * 2.4)
    const shift = door.w / 4 + s.open * (door.w / 2 - 0.05)
    if (left.current) left.current.position.x = -shift
    if (right.current) right.current.position.x = shift
  })
  const color = door.glass ? '#7dd3fc' : '#64748b'
  return (
    <group position={[door.x, y, door.z]} rotation={[0, door.axis === 'x' ? 0 : Math.PI / 2, 0]}
      {...usable(door.badge && !badge ? 'Locked: collect your badge at reception' : '', door.badge && !badge ? () => onDoor('denied') : null)}>
      {[left, right].map((ref, i) => (
        <group key={i} ref={ref} position={[(i ? 1 : -1) * door.w / 4, 0, 0]}>
          <Box size={[door.w / 2 - 0.01, 2.4, 0.05]} color={color} metal={0.7} rough={0.3} opacity={door.glass ? 0.3 : 1} at={[0, 1.2, 0]} />
          <Box size={[0.04, 0.4, 0.09]} color="#e2e8f0" metal={0.9} at={[(i ? -1 : 1) * (door.w / 4 - 0.1), 1.15, 0]} />
        </group>
      ))}
      <Box size={[door.w + 0.16, 0.12, 0.2]} color="#1f2937" at={[0, 2.46, 0]} />
      <Box size={[door.w, door.level ? 0.9 : 1.45, 0.14]} color={door.level ? '#c3cbd6' : '#d6d3cd'} metal={0} rough={0.9}
        at={[0, 2.52 + (door.level ? 0.45 : 0.72), 0]} />
      {door.badge && [-1, 1].map((side) => (
        <group key={side} position={[door.w / 2 + 0.18, 1.2, side * 0.11]}>
          <Box size={[0.1, 0.16, 0.04]} color="#111827" at={[0, 0, 0]} />
          <Box size={[0.03, 0.02, 0.01]} color={badge ? '#22c55e' : '#ef4444'} basic at={[0, 0.05, side * 0.024]} />
        </group>
      ))}
    </group>
  )
}

/** The lift car rides with the walker; its doors stay shut while it moves. */
function LiftCar({ player, lift }) {
  const car = useRef(null)
  const doors = [useRef(null), useRef(null)]
  const open = useRef(1)
  const rest = useRef(0)
  const cx = (LIFT.x1 + LIFT.x2) / 2
  const cz = (LIFT.z1 + LIFT.z2) / 2
  const depth = LIFT.z2 - LIFT.z1
  useFrame((_, dt) => {
    const p = player.current
    const inside = p.x > LIFT.x1 && p.z < LIFT.z2
    if (lift.current) rest.current = p.y
    else if (inside) rest.current = levelOf(p.y) * FLOOR_H
    if (car.current) car.current.position.y = rest.current
    const near = levelOf(p.y) === levelOf(rest.current) && Math.hypot(p.x - cx, p.z - cz) < 3.2
    const want = !lift.current && near ? 1 : 0
    open.current += Math.sign(want - open.current) * Math.min(Math.abs(want - open.current), dt * 2)
    doors.forEach((d, i) => { if (d.current) d.current.position.z = cz + (i ? 1 : -1) * (depth / 4 + open.current * (depth / 2 - 0.1)) })
  })
  return (
    <group ref={car} raycast={() => null}>
      {doors.map((d, i) => (
        <group key={i} ref={d} position={[LIFT.x1 + 0.03, 1.2, cz]}>
          <Box size={[0.04, 2.35, depth / 2 - 0.02]} color="#aab4c2" metal={0.85} rough={0.3} at={[0, 0, 0]} />
        </group>
      ))}
      <Box size={[LIFT.x2 - LIFT.x1 - 0.1, 0.04, depth - 0.1]} color="#94a3b8" metal={0.6} at={[cx, 0.035, cz]} />
      <Box size={[LIFT.x2 - LIFT.x1 - 0.1, 0.06, depth - 0.1]} color="#e2e8f0" at={[cx, 2.46, cz]} />
    </group>
  )
}

/** The box in your arms while you carry hardware to a rack. */
function Carried({ item }) {
  const ref = useRef(null)
  const offset = useMemo(() => new THREE.Vector3(), [])
  useFrame(({ camera }) => {
    if (!ref.current) return
    offset.set(0, -0.34, -0.72).applyQuaternion(camera.quaternion)
    ref.current.position.copy(camera.position).add(offset)
    ref.current.quaternion.copy(camera.quaternion)
  })
  const h = Math.max(0.05, item.units * 0.045)
  return (
    <group ref={ref}>
      <Box size={[0.4, h, 0.26]} color={item.item === 'switch' ? '#1e3a5f' : '#475569'} metal={0.6} at={[0, 0, 0]} />
      <Box size={[0.4, 0.008, 0.008]} color="#f59e0b" basic at={[0, h / 2, 0.13]} />
    </group>
  )
}

/** Shows only the floor you are on (both while climbing), so half the building is never drawn. */
function Floors({ player, levels, outside, inspecting }) {
  useFrame(() => {
    // A close-up of a machine shows its floor, wherever the walker was standing when it was picked.
    const p = inspecting ? { x: 0, y: FLOOR_H, z: 0 } : player.current
    // the stairwell is open to both floors
    const between = (p.x > 8 && p.z < 1 && (levelOf(p.y) === 0 || p.x < 10.6)) || (p.y > 0.05 && p.y < FLOOR_H - 0.05)
    levels.forEach((ref, i) => { if (ref.current) ref.current.visible = between || levelOf(p.y) === i })
    if (outside.current) outside.current.visible = !between && levelOf(p.y) === 0 && p.z > 3.5
  })
  return null
}

function FrameMeter({ onFps }) {
  const acc = useRef({ n: 0, t: 0 })
  useFrame((_, dt) => {
    const a = acc.current
    a.n += 1
    a.t += dt
    if (a.t >= 1) { onFps(Math.round(a.n / a.t)); a.n = 0; a.t = 0 }
  })
  return null
}

function AiHallScene({
  hall, player, lift, selection, view, low, walking, glKey, onSelect, onExitFocus, onBadge, onDesk, onStore,
  onTickets, onLift, onLiftDone, onPlace, onHover, onStep, onDoor, onContextLost, onContextRestored, onFps, vr, carrying, onAct,
}) {
  const selected = hall.devices.find((d) => d.id === selection?.device)
  const focus = selected && view !== 'walk' ? inspectPose(selected, view) : null
  const pulledId = focus && view === 'service' ? selected.id : null
  const ground = useRef(null)
  const upper = useRef(null)
  const outside = useRef(null)
  const actions = { hall, onBadge, onDesk, onStore, onTickets }
  const hidden = usePageHidden()
  return (
    <Canvas key={glKey} frameloop={hidden ? 'never' : 'always'} dpr={low ? 1 : [1, 1.5]} gl={{ antialias: !low, powerPreference: 'high-performance' }}
      camera={{ fov: 68, near: 0.05, far: 90, position: [0, EYE, 19.5] }}>
      <ContextWatch onLost={onContextLost} onRestored={onContextRestored} />
      <color attach="background" args={['#9cc4e4']} />
      <fog attach="fog" args={['#9cc4e4', 30, 75]} />
      {!low && <Reflections />}
      <hemisphereLight args={['#f1f5f9', '#3b4252', low ? 1.45 : 1.1]} />
      <directionalLight position={[6, 14, 18]} intensity={1.25} />
      {!low && <directionalLight position={[-8, 9, -10]} intensity={0.6} color="#bcd4ff" />}
      <Rig player={player} focus={focus} walking={walking} lift={lift} onExitFocus={onExitFocus} onPlace={onPlace}
        onHover={onHover} onStep={onStep} onLiftDone={onLiftDone} />
      {vr && <VrRig player={player} vr={vr} pick={pickTarget} />}
      {onAct && <VrMenu hall={hall} selection={selection} act={onAct} />}
      {carrying && <Carried item={carrying} />}
      <LiftCar player={player} lift={lift} />
      <Floors player={player} levels={[ground, upper]} outside={outside} inspecting={Boolean(focus)} />
      <FrameMeter onFps={onFps} />
      <group ref={outside}><Outside /></group>
      <Core onLift={onLift} />
      <group ref={ground}>
        <Level level={0} {...actions} />
        {!low && <Detail level={0} />}
        <Plant hall={hall} level={0} onSelect={onSelect} selection={selection} />
        {DOORS.filter((d) => d.level === 0).map((d) => <Door key={d.id} door={d} player={player} badge={hall.badge} onDoor={onDoor} />)}
      </group>
      <group ref={upper}>
        <Level level={1} {...actions} />
        {!low && <Detail level={1} empty={(hall.colo?.bays || []).filter((b) => !hall.colo.racks[b]).join()} />}
        <Plant hall={hall} level={1} onSelect={onSelect} selection={selection} />
        {DOORS.filter((d) => d.level === 1).map((d) => <Door key={d.id} door={d} player={player} badge={hall.badge} onDoor={onDoor} />)}
        <Racks hall={hall} onSelect={onSelect} />
        <Devices hall={hall} pulledId={pulledId} selection={selection} onSelect={onSelect} />
        {hall.devices.filter((d) => d.id === pulledId || d.racked === false).map((d) => <ServiceLift key={d.id} device={d} />)}
        <Cables hall={hall} pulledId={pulledId} selection={selection} onSelect={onSelect} low={low} />
        <Leds hall={hall} />
      </group>
    </Canvas>
  )
}

// The panel, HUD and notices change far more often than the building does.
export default memo(AiHallScene)
