/* eslint-disable react/no-unknown-property -- react-three-fiber elements */
// Racks, devices with their removable parts, cables, room plant and every status light.
import { useEffect, useLayoutEffect, useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import { Box, Rotor, Sign, mat, usable, useCanvasTexture } from './aiHallKit'
import {
  BREAKER_PANEL, CABLE_COLOR, CHASSIS, FLOOR_H, PLANT, RACK, RACKS, U, cablePath, deviceCenter,
  deviceHeight, partBox, portLocal, rackOf,
} from './aiHallLayout'

const PI = Math.PI
const PART_COLOR = {
  gpu: '#3f4a5a', cpu: '#9aa5b4', dimm: '#1f7a4a', drive: '#6b7280', nic: '#2f855a', psu: '#7b8494', fan: '#1c222d',
  controller: '#14532d', sfp: '#a8b0bd', tapedrive: '#374151', board: '#14532d', rail: '#9aa3b0', cma: '#4b5563',
  heatsink: '#c2c9d4', gpubase: '#1e3a2f', nvswitch: '#b08d2f', pcisw: '#1f6f4a', bmcmod: '#1d4ed8', dpu: '#0f766e',
}
const BEZEL = { NVIDIA: ['#8a7440', '#f8fafc'], Dell: ['#232833', '#cbd5e1'], HPE: ['#14463c', '#d1fae5'], AMD: ['#3a1f22', '#fecaca'] }
const RED = '#ef4444'
const AMBER = '#f59e0b'
const GREEN = '#22c55e'
const BLUE = '#38bdf8'
const OFF = '#1f2937'

const faceTurn = (rack) => (rack.face === 1 ? 0 : PI)
/** Rows A and B past the live racks are the learner's own floor space. */
export const isBay = (hall, rack) => Boolean(hall.colo?.bays?.includes(rack.id))
const partIndex = (device, part) => {
  const same = device.parts.filter((p) => p.kind === part.kind)
  return [same.indexOf(part), same.length]
}

// ── status lights: one instanced mesh, blink pattern per light ───────────────
export function ledList(hall) {
  const out = []
  const add = (at, color, blink = 'solid', size = 0.012) => out.push({ at, color, blink, size })
  for (const device of hall.devices) {
    if (device.racked === false) continue // on the service lift, unpowered
    const rack = rackOf(device)
    const c = deviceCenter(device)
    const h = deviceHeight(device)
    const front = (x, y) => [c[0] + rack.face * x, c[1] + y, c[2] + rack.face * (CHASSIS.d / 2 + 0.016)]
    const top = h / 2 - 0.012
    add(front(CHASSIS.w / 2 - 0.022, top), !device.standby ? OFF : device.power === 'on' ? GREEN : AMBER, device.power === 'on' ? 'solid' : 'slow')
    add(front(CHASSIS.w / 2 - 0.044, top), device.health === 'critical' ? RED : device.health === 'warning' ? AMBER : BLUE,
      device.health === 'critical' ? 'fast' : device.health === 'warning' ? 'slow' : 'solid')
    add(front(CHASSIS.w / 2 - 0.066, top), device.status === 'up' ? GREEN : OFF, 'activity')
    if (device.identify) add(front(-CHASSIS.w / 2 + 0.022, top), BLUE, 'slow', 0.024) // unit ID light
    if (h > 0.06) {
      device.parts.filter((p) => p.kind === 'drive').forEach((p, i, all) => {
        const cols = Math.min(all.length, 12)
        add(front(-0.2 + (i % cols) * (0.36 / cols), -h / 2 + 0.014 + Math.floor(i / cols) * 0.02),
          !p.present ? OFF : p.health !== 'ok' ? RED : device.status === 'up' ? GREEN : OFF, p.health !== 'ok' ? 'fast' : 'activity', 0.008)
      })
    }
    for (const cable of device.cables) {
      if (cable.type === 'power') continue
      const l = portLocal(device, cable)
      add([c[0] + rack.face * (l[0] + 0.012), c[1] + l[1] - 0.014, c[2] + rack.face * (l[2] - 0.012)],
        cable.link ? GREEN : cable.connected ? AMBER : OFF, cable.link ? 'activity' : 'slow', 0.007)
    }
    device.parts.filter((p) => p.kind === 'psu').forEach((p, i, all) => {
      const box = partBox(p, h, i, all.length)
      add([c[0] + rack.face * box.pos[0], c[1] + box.pos[1], c[2] - rack.face * (CHASSIS.d / 2 + 0.024)],
        !p.present ? OFF : p.health !== 'ok' ? AMBER : device.psu_live.includes(p.id) ? GREEN : OFF, p.health !== 'ok' ? 'slow' : 'solid', 0.008)
    })
  }
  for (const item of hall.colo?.items || []) {
    const rack = item.bay && RACKS.find((r) => r.id === item.bay)
    if (!rack) continue
    const y = FLOOR_H + RACK.base + (item.u - 1) * U + (item.units * U) / 2
    const z = rack.z + rack.face * 0.45
    add([rack.x + rack.face * 0.2, y, z], item.failed ? RED : item.on ? GREEN : AMBER, item.failed ? 'fast' : 'solid')
    add([rack.x + rack.face * 0.17, y, z], item.online ? GREEN : OFF, 'activity')
  }
  for (const rack of RACKS) {
    if (isBay(hall, rack) && !hall.colo.racks[rack.id]) continue
    const mine = hall.devices.filter((d) => d.rack === rack.id)
    const bad = mine.some((d) => d.health === 'critical') ? RED : mine.some((d) => d.health === 'warning') ? AMBER : GREEN
    add([rack.x, FLOOR_H + RACK.h + 0.045, rack.z + rack.face * 0.4], bad, bad === RED ? 'fast' : bad === AMBER ? 'slow' : 'solid', 0.05)
    hall.pdus.filter((p) => p.rack === rack.id).forEach((p) => {
      const live = p.on && hall.ups.find((u) => u.feed === p.feed)?.online
      add([rack.x + (p.feed === 'A' ? -1 : 1) * rack.face * 0.285, FLOOR_H + 1.86, rack.z - rack.face * 0.55], live ? GREEN : RED, live ? 'solid' : 'fast', 0.022)
    })
    if (!rack.live && !isBay(hall, rack)) {
      for (let i = 0; i < 12; i += 1) {
        const y = FLOOR_H + 0.22 + i * U * 3.4
        add([rack.x + 0.19, y, rack.z + rack.face * 0.425], GREEN, 'activity')
        add([rack.x + 0.16, y, rack.z + rack.face * 0.425], BLUE, i % 4 ? 'activity' : 'solid')
        add([rack.x - 0.19, y, rack.z - rack.face * 0.425], AMBER, 'activity')
      }
    }
  }
  return out
}

export function Leds({ hall }) {
  const ref = useRef(null)
  const list = useMemo(() => ledList(hall), [hall])
  const clock = useRef(0)
  useLayoutEffect(() => {
    const m = new THREE.Matrix4()
    const color = new THREE.Color()
    list.forEach((led, i) => {
      m.makeScale(led.size, led.size, led.size)
      m.setPosition(...led.at)
      ref.current.setMatrixAt(i, m)
      ref.current.setColorAt(i, color.set(led.color))
    })
    ref.current.instanceMatrix.needsUpdate = true
    ref.current.instanceColor.needsUpdate = true
  }, [list])
  useFrame(({ clock: time }) => {
    const t = time.elapsedTime
    if (t - clock.current < 0.09 || !ref.current?.instanceColor) return
    clock.current = t
    const color = new THREE.Color()
    list.forEach((led, i) => {
      if (led.blink === 'solid') return
      const lit = led.blink === 'fast' ? (t * 5) % 1 < 0.5
        : led.blink === 'slow' ? (t * 1.4) % 1 < 0.6
          : Math.sin(t * 11 + i * 12.9898) + Math.sin(t * 6.3 + i * 4.1) > -0.6
      ref.current.setColorAt(i, color.set(led.color).multiplyScalar(lit ? 1 : 0.18))
    })
    ref.current.instanceColor.needsUpdate = true
  })
  return (
    <instancedMesh key={list.length} ref={ref} args={[undefined, undefined, list.length]} frustumCulled={false} raycast={() => null}>
      <boxGeometry args={[1, 1, 1]} />
      <meshBasicMaterial toneMapped={false} />
    </instancedMesh>
  )
}

// ── racks ────────────────────────────────────────────────────────────────────
const ITEM_COLOR = { web: '#334155', storage: '#3f3a2c', gpu: '#2a3f36', switch: '#1e3a5f' }

/** An unrented bay: floor tape and a sign. Click it to stand a rack there. */
function EmptyBay({ rack, onSelect }) {
  return (
    <group position={[rack.x, FLOOR_H, rack.z]} rotation={[0, faceTurn(rack), 0]} {...usable(`Empty bay ${rack.id}: stand a rack here`, () => onSelect({ bay: rack.id }))}>
      <Box size={[RACK.w - 0.06, 0.012, RACK.d - 0.06]} color="#334155" at={[0, 0.006, 0]} />
      {[-1, 1].map((s) => <Box key={s} size={[0.025, 0.016, RACK.d - 0.04]} color="#facc15" basic at={[s * (RACK.w / 2 - 0.04), 0.008, 0]} />)}
      <Sign text={`Bay ${rack.id} · free`} width={0.44} at={[0, 0.35, RACK.d / 2 - 0.05]} color="#fde68a" />
    </group>
  )
}

/** The hardware the learner has racked: faceplates, their supply colour and the cables actually run. */
function OwnHardware({ rack, items, onSelect }) {
  return items.map((item) => {
    const h = item.units * U - 0.006
    const y = RACK.base + (item.u - 1) * U + h / 2
    const uplink = items.find((i) => i.id === item.uplink)
    return (
      <group key={item.id} position={[0, y, 0]}>
        <group {...usable(`${item.name}${item.problem ? ` · ${item.problem}` : ''}`, () => onSelect({ item: item.id, bay: rack.id }))}>
          <Box size={[CHASSIS.w, h, CHASSIS.d]} color={ITEM_COLOR[item.item]} metal={0.6} at={[0, 0, 0]} />
          <Sign text={item.name.split(' ').slice(0, 2).join(' ')} width={0.2} at={[-0.08, 0, CHASSIS.d / 2 + 0.004]} />
          {item.item === 'gpu' && [0.06, 0.12, 0.18].map((x) => <Rotor key={x} spin={item.on} radius={0.027} at={[x, 0, CHASSIS.d / 2 + 0.006]} />)}
        </group>
        {item.feeds.map((feed) => (
          <Box key={feed} size={[0.012, 0.012, 0.09]} color={feed === 'A' ? '#c0392b' : '#2563eb'} at={[feed === 'A' ? -0.2 : 0.2, 0, -CHASSIS.d / 2 - 0.045]} />
        ))}
        {uplink && (
          <Box size={[0.008, Math.abs((uplink.u - item.u) * U) + 0.01, 0.008]} color="#e2e8f0"
            at={[0.12, ((uplink.u - item.u) * U) / 2, -CHASSIS.d / 2 - 0.02]} />
        )}
        {item.fibre && <Box size={[0.008, RACK.h - y, 0.008]} color="#22d3ee" at={[0.15, (RACK.h - y) / 2, -CHASSIS.d / 2 - 0.03]} />}
      </group>
    )
  })
}

/** Patch panel with numbered ports at the top of each live rack. */
function PatchPanel({ rack }) {
  const y = RACK.base + 40.5 * U
  return (
    <group position={[0, y, RACK.d / 2 - 0.07]}>
      <Box size={[CHASSIS.w, U * 0.9, 0.03]} color="#111827" at={[0, 0, 0]} />
      {Array.from({ length: 12 }, (_, i) => <Box key={i} size={[0.018, 0.016, 0.006]} color={i % 4 ? '#475569' : '#facc15'} at={[-0.1 + i * 0.026, 0, 0.018]} />)}
      <Sign text={`PP-${rack.id}`} width={0.09} at={[-0.18, 0, 0.018]} />
    </group>
  )
}

function Rack({ rack, hall, onSelect }) {
  const mine = isBay(hall, rack) ? (hall.colo.items || []).filter((i) => i.bay === rack.id) : []
  const used = hall.devices.filter((d) => d.rack === rack.id).map((d) => [d.u, d.u + d.height])
  const pdus = hall.pdus.filter((p) => p.rack === rack.id)
  const blanks = rack.live ? Array.from({ length: 41 }, (_, i) => i + 1).filter((u) => used.every(([a, b]) => u < a || u >= b)) : []
  return (
    <group position={[rack.x, FLOOR_H, rack.z]} rotation={[0, faceTurn(rack), 0]}>
      {[[-1, -1], [-1, 1], [1, -1], [1, 1]].map(([sx, sz]) => (
        <Box key={`${sx}${sz}`} size={[0.035, RACK.h, 0.035]} color="#141922" metal={0.7}
          at={[sx * (RACK.w / 2 - 0.018), RACK.h / 2, sz * (RACK.d / 2 - 0.018)]} />
      ))}
      <Box size={[RACK.w, 0.05, RACK.d]} color="#141922" at={[0, RACK.h, 0]} />
      <Box size={[RACK.w, 0.08, RACK.d]} color="#141922" at={[0, 0.04, 0]} />
      {[-1, 1].map((s) => <Box key={s} size={[0.012, RACK.h - 0.1, RACK.d - 0.06]} color="#1c2330" at={[s * RACK.w / 2, RACK.h / 2, 0]} />)}
      <Sign text={`Rack ${rack.id}`} width={0.4} at={[0, RACK.h + 0.12, RACK.d / 2]} />
      {rack.live && <PatchPanel rack={rack} />}
      {isBay(hall, rack) && <OwnHardware rack={rack} items={mine} onSelect={onSelect} />}
      {isBay(hall, rack) && hall.colo.racks[rack.id]?.tripped && <Sign text="BREAKER TRIPPED" width={0.4} at={[0, 1.5, RACK.d / 2 + 0.02]} color="#fca5a5" bg="#7f1d1d" />}
      {pdus.map((p) => (
        <Box key={p.id} size={[0.05, 1.7, 0.05]} color={p.feed === 'A' ? '#7f1d1d' : '#1e3a8a'} at={[(p.feed === 'A' ? -1 : 1) * 0.285, 0.98, -RACK.d / 2 - 0.02]} />
      ))}
      {blanks.map((u) => <Box key={u} size={[CHASSIS.w, U * 0.86, 0.01]} color="#232b3a" at={[0, RACK.base + (u - 0.5) * U, RACK.d / 2 - 0.06]} />)}
      {!rack.live && !isBay(hall, rack) && Array.from({ length: 12 }, (_, i) => (
        <group key={i} position={[0, 0.22 + i * U * 3.4, 0]}>
          <Box size={[CHASSIS.w, U * 2.6, 0.84]} color={i % 4 === 3 ? '#2b3444' : '#222a36'} at={[0, 0, 0]} />
          <Box size={[0.26, U * 1.3, 0.004]} color="#0b0f16" at={[-0.06, 0, 0.422]} />
        </group>
      ))}
    </group>
  )
}
export const Racks = ({ hall, onSelect }) => RACKS.map((r) => (
  <group key={r.id}>
    {/* soft contact shadow so racks sit on the floor */}
    <mesh position={[r.x, FLOOR_H + 0.004, r.z]} rotation={[-PI / 2, 0, 0]} material={mat('#000000', { basic: true, opacity: 0.28 })} raycast={() => null}>
      <planeGeometry args={[RACK.w + 0.06, RACK.d + 0.22]} />
    </mesh>
    {isBay(hall, r) && !hall.colo.racks[r.id] ? <EmptyBay rack={r} onSelect={onSelect} /> : <Rack rack={r} hall={hall} onSelect={onSelect} />}
  </group>
))

// ── devices ──────────────────────────────────────────────────────────────────
function Part({ part, box, powered, selected, onPick, deviceId }) {
  const [w, h, d] = box.size
  const failed = part.health !== 'ok'
  const usage = usable(`${deviceId} ${part.slot}${!part.present ? ' (empty)' : failed ? ' (FAILED)' : ''}`, onPick)
  if (!part.present) {
    return (
      <group position={box.pos}>
        <mesh position={[0, -h / 2 + 0.004, 0]} {...usage}>
          <boxGeometry args={[w, 0.006, d]} />
          <meshBasicMaterial color={selected ? BLUE : '#f97316'} wireframe />
        </mesh>
      </group>
    )
  }
  return (
    <group position={box.pos} {...usage}>
      <Box size={box.size} color={selected ? BLUE : failed ? '#7f1d1d' : PART_COLOR[part.kind]} metal={0.6} rough={0.45}
        emissive={selected ? '#0c4a6e' : failed ? '#dc2626' : '#000000'} glow={0.6} at={[0, 0, 0]} />
      {part.kind === 'gpu' && Array.from({ length: 8 }, (_, i) => (
        <Box key={i} size={[0.004, 0.016, d * 0.92]} color="#b8c0cc" metal={0.8} rough={0.3} at={[-w / 2 + 0.01 + i * (w - 0.02) / 7, h / 2 + 0.008, 0]} />
      ))}
      {part.kind === 'gpu' && <Box size={[w * 1.02, 0.012, 0.014]} color="#c8a046" metal={0.9} rough={0.3} at={[0, h / 2, d / 2 - 0.008]} />}
      {part.kind === 'cpu' && <Box size={[w * 0.7, 0.01, d * 0.7]} color="#d4af37" metal={0.9} rough={0.25} at={[0, h / 2 + 0.005, 0]} />}
      {part.kind === 'dimm' && <Box size={[w * 1.05, 0.005, d * 0.9]} color="#111827" at={[0, h / 2 + 0.002, 0]} />}
      {part.kind === 'board' && [[-0.17, 0.08], [0.17, 0.08], [0, -0.24], [-0.06, -0.06], [0.07, -0.05]].map(([x, z]) => (
        <Box key={`${x}${z}`} size={[0.05, 0.008, 0.05]} color="#1f2937" at={[x, h / 2 + 0.004, z]} />
      ))}
      {part.kind === 'rail' && [-0.3, 0, 0.3].map((z) => <Box key={z} size={[w * 1.15, h * 0.5, 0.03]} color="#475569" metal={0.9} at={[0, 0, z]} />)}
      {part.kind === 'cma' && (
        <group>
          {[-1, 1].map((s) => <Box key={s} size={[0.02, h, 0.11]} color="#374151" metal={0.8} at={[s * w / 2, 0, 0.045]} />)}
          {[-0.13, 0, 0.13].map((x) => <Box key={x} size={[0.012, h * 2.2, d * 1.3]} color="#0b0f16" at={[x, 0, 0]} />)}
        </group>
      )}
      {part.kind === 'heatsink' && Array.from({ length: 9 }, (_, i) => (
        <Box key={i} size={[0.003, 0.016, d * 0.95]} color="#e2e8f0" metal={0.9} rough={0.3} at={[-w / 2 + 0.006 + i * (w - 0.012) / 8, h / 2 + 0.008, 0]} />
      ))}
      {part.kind === 'nvswitch' && <Box size={[w * 0.6, 0.012, d * 0.7]} color="#d4af37" metal={0.9} rough={0.25} at={[0, h / 2 + 0.006, 0]} />}
      {part.kind === 'fan' && <Rotor spin={powered && !failed} radius={Math.min(w, d) * 0.42} at={[0, h / 2 + 0.002, 0]} turn={[-PI / 2, 0, 0]} />}
      {part.kind === 'controller' && [[-0.05, -0.06], [0.05, 0.02], [-0.02, 0.07]].map(([x, z]) => <Box key={x} size={[0.05, 0.012, 0.05]} color="#1f2937" at={[x, h / 2 + 0.006, z]} />)}
      {['drive', 'psu', 'nic', 'sfp', 'tapedrive'].includes(part.kind) && (
        <Box size={[w * 0.55, 0.005, 0.01]} color="#f97316" at={[0, h / 2 + 0.003, part.kind === 'psu' || part.kind === 'nic' ? -d / 2 + 0.012 : d / 2 - 0.01]} />
      )}
      {(part.kind === 'drive' || part.kind === 'psu' || part.kind === 'sfp') && (
        <Box size={[0.008, 0.006, 0.008]} color={failed ? RED : powered ? GREEN : '#334155'} basic at={[w * 0.3, h / 2 + 0.005, 0]} />
      )}
    </group>
  )
}

function Bezel({ device, height }) {
  const tex = useCanvasTexture((g, w, h) => {
    const [bg, fg] = BEZEL[device.vendor] || ['#222', '#fff']
    g.fillStyle = bg
    g.fillRect(0, 0, w, h)
    g.fillStyle = 'rgba(0,0,0,0.45)'
    for (let y = 5; y < h - 5; y += 9) for (let x = 6 + ((y / 9) % 2) * 5; x < w - 6; x += 10) g.fillRect(x, y, 5, 5)
    const tag = `${device.vendor}  ${device.id}`
    g.font = `700 ${Math.min(24, h - 6)}px system-ui, sans-serif`
    g.fillStyle = '#0b0f16'
    g.fillRect(10, Math.max(1, h / 2 - 18), g.measureText(tag).width + 16, Math.min(36, h - 2))
    g.fillStyle = fg
    g.textBaseline = 'middle'
    g.fillText(tag, 18, h / 2)
  }, 512, Math.max(32, Math.round(512 * (height / CHASSIS.w))), `${device.id}|${height}`)
  return (
    <mesh position={[0, 0, CHASSIS.d / 2 + 0.006]}>
      <planeGeometry args={[CHASSIS.w, height]} />
      <meshStandardMaterial map={tex} emissive="#ffffff" emissiveMap={tex} emissiveIntensity={0.45} roughness={0.55} metalness={0.3} />
    </mesh>
  )
}

/** What tells the makes apart from across the aisle: handles, grilles, panels and badges. */
export const FRONTS = {
  Dell: (w, h) => [
    { size: [0.014, h * 0.8, 0.026], at: [-w / 2 + 0.012, 0], color: '#0b0f16' },
    { size: [0.014, h * 0.8, 0.026], at: [w / 2 - 0.012, 0], color: '#0b0f16' },
    { size: [0.09, Math.min(0.03, h * 0.45), 0.004], at: [0.02, 0], color: '#38bdf8' }, // front LCD
    ...[-3, -2, -1].map((i) => ({ size: [0.03, h * 0.7, 0.004], at: [i * 0.045 + 0.02, 0], color: '#111827' })),
  ],
  HPE: (w, h) => [
    { size: [w * 0.96, 0.008, 0.006], at: [0, h / 2 - 0.008], color: '#01a982' },
    { size: [0.05, Math.min(0.024, h * 0.4), 0.02], at: [w / 2 - 0.05, -h / 4], color: '#01a982' }, // pull tab
    ...[0, 1, 2, 3, 4, 5].map((i) => ({ size: [0.008, h * 0.6, 0.004], at: [-0.02 + i * 0.022, 0], color: '#0f172a' })),
  ],
  NVIDIA: (w, h) => [
    { size: [w * 0.98, 0.012, 0.014], at: [0, h / 2 - 0.006], color: '#c8a046' },
    { size: [w * 0.98, 0.012, 0.014], at: [0, -h / 2 + 0.006], color: '#c8a046' },
    { size: [0.02, h * 0.86, 0.03], at: [-w / 2 + 0.03, 0], color: '#c8a046' },
    { size: [0.02, h * 0.86, 0.03], at: [w / 2 - 0.03, 0], color: '#c8a046' },
    { size: [w * 0.5, h * 0.55, 0.003], at: [0.02, 0], color: '#3f3a2c' }, // foam grille
  ],
  AMD: (w, h) => [
    { size: [0.012, h * 0.9, 0.008], at: [-w / 2 + 0.01, 0], color: '#ed1c24' },
    ...[0, 1, 2, 3, 4, 5, 6, 7].flatMap((i) => [-1, 1].map((r) => ({ size: [0.016, Math.min(0.016, h * 0.3), 0.004], at: [-0.04 + i * 0.026, r * h * 0.2 + (i % 2) * 0.006], color: '#0b0f16' }))),
  ],
}

function Device({ device, pulled, selection, onSelect }) {
  const height = deviceHeight(device)
  const rack = rackOf(device)
  const powered = device.power === 'on' && device.standby
  const selPart = selection?.device === device.id ? selection.part : null
  const wall = Math.min(0.008, height / 4)
  const choose = usable(`${device.id} · ${device.model}`, () => onSelect({ device: device.id }))
  const parts = pulled ? device.parts : []
  // Visible on a closed chassis too: rear supplies and the cable arm.
  const outer = pulled ? [] : device.parts.filter((p) => p.kind === 'psu' || p.kind === 'cma')
  return (
    <group position={deviceCenter(device, pulled)} rotation={[0, faceTurn(rack), 0]}>
      <group {...choose}>
        <Box size={[CHASSIS.w, wall, CHASSIS.d]} color="#8b95a5" metal={0.75} at={[0, -height / 2, 0]} />
        {[-1, 1].map((s) => <Box key={s} size={[wall, height, CHASSIS.d]} color="#6b7483" metal={0.7} at={[s * CHASSIS.w / 2, 0, 0]} />)}
        {!pulled && (
          <>
            <Box size={[CHASSIS.w, height, wall]} color="#3b4350" at={[0, 0, CHASSIS.d / 2 - 0.004]} />
            <Box size={[CHASSIS.w, height, wall]} color="#2b313c" at={[0, 0, -CHASSIS.d / 2 + 0.004]} />
            <Bezel device={device} height={height} />
            {device.kind !== 'switch' && device.kind !== 'router' && (FRONTS[device.vendor]?.(CHASSIS.w, height) || []).map((f, i) => (
              <Box key={i} size={f.size} color={f.color} metal={0.7} rough={0.35} at={[f.at[0], f.at[1], CHASSIS.d / 2 + 0.014]} />
            ))}
          </>
        )}
        {/* Lid covers boards and cards; front bays, optics and supplies stay reachable. */}
        {!device.lid_open && (
          <group>
            <Box size={[CHASSIS.w - wall, wall, 0.47]} color="#aab2bf" metal={0.8} rough={0.35} at={[0, height / 2, -0.085]} />
            {pulled && <Sign text={`${device.id} · lid closed`} width={0.26} flat at={[0, height / 2 + 0.006, -0.085]} />}
          </group>
        )}
        {/* machines with a removable system board draw it as a part */}
        {pulled && !device.parts.some((p) => p.kind === 'board') && (
          <Box size={[CHASSIS.w - 0.02, 0.004, 0.55]} color="#14532d" at={[0, -height / 2 + 0.006, -0.04]} />
        )}
      </group>
      {/* rear ports */}
      {device.cables.map((c) => {
        const sel = selection?.device === device.id && selection.cable === c.id
        return (
          <Box key={c.id} size={[c.type === 'power' ? 0.045 : 0.022, Math.min(c.type === 'power' ? 0.03 : 0.018, height - 0.006), 0.018]}
            color={sel ? BLUE : c.connected ? CABLE_COLOR(c) : '#0b0f16'} at={portLocal(device, c)}
            {...usable(`${device.id} ${c.port} ${c.type} port${c.connected ? '' : ' (unplugged)'}`, () => onSelect({ device: device.id, cable: c.id }))} />
        )
      })}
      {parts.map((p) => (
        <Part key={p.id} part={p} box={partBox(p, height, ...partIndex(device, p))} powered={powered} selected={selPart === p.id}
          deviceId={device.id} onPick={() => onSelect({ device: device.id, part: p.id })} />
      ))}
      {outer.map((p) => {
        const b = partBox(p, height, ...partIndex(device, p))
        const box = p.kind === 'cma' ? b : { pos: [b.pos[0], b.pos[1], -CHASSIS.d / 2 - 0.005], size: [b.size[0], b.size[1], 0.022] }
        return (
          <Part key={p.id} part={p} box={box}
            powered={powered} selected={selPart === p.id} deviceId={device.id} onPick={() => onSelect({ device: device.id, part: p.id })} />
        )
      })}
    </group>
  )
}

export function Devices({ hall, pulledId, selection, onSelect }) {
  // A chassis taken out of its rack stays on the lift whether or not you are looking at it.
  return hall.devices.map((d) => <Device key={d.id} device={d} pulled={d.id === pulledId || d.racked === false} selection={selection} onSelect={onSelect} />)
}

/** The scissor lift a pulled chassis rests on. */
export function ServiceLift({ device }) {
  const [x, , z] = deviceCenter(device, true)
  return (
    <group position={[x, FLOOR_H, z]}>
      <Box size={[0.52, 0.04, 0.82]} color="#f59e0b" at={[0, 0.83, 0]} />
      <Box size={[0.08, 0.82, 0.08]} color="#374151" at={[0, 0.41, 0]} />
      <Box size={[0.6, 0.06, 0.7]} color="#374151" at={[0, 0.05, 0]} />
    </group>
  )
}

// ── cables ───────────────────────────────────────────────────────────────────
function Cable({ points, radius, color, emissive, low, label, onPick, loose }) {
  const key = `${JSON.stringify(points)}|${low}`
  const geo = useMemo(() => {
    const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)), false, 'catmullrom', 0.08)
    return new THREE.TubeGeometry(curve, low ? 24 : 56, radius, low ? 3 : 5, false)
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => geo.dispose(), [geo])
  return (
    <group {...usable(label, onPick)}>
      <mesh geometry={geo} material={mat(color, { rough: 0.55, emissive })} />
      {points.length > 1 && <Box size={[radius * 3.2, radius * 3.2, radius * 3.2]} color="#fde047" at={points[loose ? points.length - 2 : 1]} />}
      {loose && <Box size={[0.045, 0.03, 0.065]} color="#f97316" emissive="#7c2d12" at={points[points.length - 1]} />}
    </group>
  )
}

export function Cables({ hall, pulledId, selection, onSelect, low }) {
  const byId = new Map(hall.devices.map((d) => [d.id, d]))
  return hall.devices.flatMap((device) => (device.id === pulledId ? [] : device.cables.map((cable) => {
    const selected = selection?.device === device.id && selection.cable === cable.id
    // Low graphics draws only the cables that matter: selected device and anything unplugged.
    if (low && cable.connected && selection?.device !== device.id) return null
    return (
      <Cable key={`${device.id}-${cable.id}`} points={cablePath(device, cable, byId.get(cable.to))} low={low}
        radius={cable.type === 'power' ? 0.01 : cable.type === 'bmc' ? 0.0045 : 0.0065}
        color={selected ? BLUE : CABLE_COLOR(cable)} emissive={selected ? '#0369a1' : '#000000'} loose={!cable.connected}
        label={`${device.id} ${cable.port} → ${cable.to}${cable.to_port ? ` ${cable.to_port}` : ''}`}
        onPick={() => onSelect({ device: device.id, cable: cable.id })} />
    )
  })))
}

// ── room plant ───────────────────────────────────────────────────────────────
const unitsOf = (hall) => [
  ...hall.ups.map((u) => ({ id: u.id, on: u.online, kind: 'ups' })),
  ...hall.cracs.map((u) => ({ id: u.id, on: u.running, kind: 'crac' })),
  ...hall.chillers.map((u) => ({ id: u.id, on: u.running, kind: 'chiller' })),
  { id: 'GENERATOR', on: hall.generator_ok, kind: 'gen' },
  { id: 'UTILITY', on: hall.utility, kind: 'feed' },
]

const UNIT_COLOR = { ups: '#374151', crac: '#cbd5e1', chiller: '#64748b', gen: '#ca8a04', feed: '#475569' }

export function Plant({ hall, level, onSelect, selection }) {
  return (
    <group>
      {unitsOf(hall).filter((u) => PLANT[u.id].level === level).map((u) => {
        const p = PLANT[u.id]
        const sel = selection?.unit === u.id
        const side = u.kind === 'crac' || u.kind === 'feed' // front faces +x, otherwise +z
        const front = side ? [p.w / 2 + 0.01, 0, 0] : [0, 0, p.d / 2 + 0.01]
        const turn = side ? PI / 2 : 0
        return (
          <group key={u.id} position={[p.x, level * FLOOR_H + p.h / 2, p.z]} {...usable(`${u.id} (${u.on ? 'on' : 'off'})`, () => onSelect({ unit: u.id }))}>
            <Box size={[p.w, p.h, p.d]} color={sel ? '#0e4f73' : UNIT_COLOR[u.kind]} metal={0.55} at={[0, 0, 0]} />
            <Box size={[0.07, 0.07, 0.07]} color={u.on ? GREEN : RED} basic at={[front[0], p.h / 2 - 0.14, front[2]]} />
            {u.kind === 'crac' && [-0.5, 0.5].map((z) => <Rotor key={z} spin={u.on} radius={0.4} blades={7} at={[p.w / 2 + 0.012, 0.2, z]} turn={[0, PI / 2, 0]} />)}
            {u.kind === 'chiller' && [-0.55, 0.55].map((x) => <Rotor key={x} spin={u.on} radius={0.42} blades={6} at={[x, 0.1, p.d / 2 + 0.012]} />)}
            <Sign text={`${u.id}  ${u.on ? 'ON' : 'OFF'}`} width={1} color={u.on ? '#86efac' : '#fca5a5'}
              at={[front[0] * 1.02, p.h / 2 + 0.16, front[2] * 1.02]} turn={turn} />
          </group>
        )
      })}
      {level === 0 && (
        <group position={[BREAKER_PANEL.x, 0, BREAKER_PANEL.z]} {...usable('Rack PDU breaker panel', () => onSelect({ unit: 'PDU' }))}>
          <Box size={[BREAKER_PANEL.w, BREAKER_PANEL.h, BREAKER_PANEL.d]} color="#9ca3af" metal={0.6} at={[0, 1.35, 0]} />
          {hall.pdus.map((p, i) => (
            <Box key={p.id} size={[0.04, 0.16, 0.1]} color={p.on ? GREEN : RED} basic at={[-0.16, p.feed === 'A' ? 1.65 : 1.2, -1.3 + Math.floor(i / 2) * 0.36]} />
          ))}
          <Sign text="Rack PDU breakers (top A, bottom B)" width={2.2} at={[-0.17, 2.3, 0]} turn={-PI / 2} />
        </group>
      )}
    </group>
  )
}
