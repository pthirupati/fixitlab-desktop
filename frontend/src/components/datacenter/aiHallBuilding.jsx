/* eslint-disable react/no-unknown-property -- react-three-fiber elements */
// The building itself: outside, walls, floors and ceilings, stairs, lift, rooms and furniture.
import { useMemo } from 'react'
import * as THREE from 'three'
import { Box, Instances, Screen, Sign, mat, speckle, usable, useCanvasTexture } from './aiHallKit'
import { FLOOR_H, FURNITURE, LIFT, PLANT, STAIRS, WALLS } from './aiHallLayout'

const PI = Math.PI
const AUTO = { ...usable('', null) }

function Floor({ size, at, base, line, tile = 0.6, rough = 0.8 }) {
  const tex = useCanvasTexture((g, w, h) => {
    g.fillStyle = base
    g.fillRect(0, 0, w, h)
    speckle(g, w, h, 900)
    g.strokeStyle = line
    g.lineWidth = 3
    g.strokeRect(0, 0, w, h)
  }, 128, 128, `${base}${line}`)
  const map = useMemo(() => {
    const t = tex.clone()
    t.wrapS = t.wrapT = THREE.RepeatWrapping
    t.repeat.set(size[0] / tile, size[1] / tile)
    t.needsUpdate = true
    return t
  }, [tex, size, tile])
  return (
    <mesh rotation={[-PI / 2, 0, 0]} position={at}>
      <planeGeometry args={size} />
      <meshStandardMaterial map={map} roughness={rough} metalness={0.15} />
    </mesh>
  )
}

const LIGHTS = [0, 1].map((level) => [-11, -7, -3, 1, 5, 11].flatMap((x) => [-9, -4.8, 0, 5, 9]
  .map((z) => [x, level * FLOOR_H + (level ? 3.37 : 3.86), z])))
const LIGHT_SIZE = [1.3, 0.03, 0.22]

function Walls({ level }) {
  const height = level ? 3.4 : FLOOR_H - 0.1
  return WALLS[level].filter((w) => !w.rail).map((w, i) => {
    const y = level * FLOOR_H
    if (w.glass) {
      return (
        <group key={i}>
          <Box size={[w.w, 1, w.d]} color="#cbd5e1" at={[w.x, y + 0.5, w.z]} />
          <Box size={[0.05, 1.7, w.d]} color="#7dd3fc" at={[w.x, y + 1.85, w.z]} opacity={0.18} />
          <Box size={[w.w, height - 2.7, w.d]} color="#cbd5e1" at={[w.x, y + 2.7 + (height - 2.7) / 2, w.z]} />
        </group>
      )
    }
    return (
      <group key={i}>
        <Box size={[w.w, height, w.d]} color={level ? '#c3cbd6' : '#d6d3cd'} rough={0.92} metal={0} at={[w.x, y + height / 2, w.z]} />
        <Box size={[w.w + 0.02, 0.12, w.d + 0.02]} color="#475569" at={[w.x, y + 0.06, w.z]} />
      </group>
    )
  })
}

function Rails() {
  const run = STAIRS.zBottom - STAIRS.zTop
  const slope = Math.atan2(FLOOR_H, run)
  const mid = (STAIRS.zTop + STAIRS.zBottom) / 2
  return (
    <group>
      {Array.from({ length: 24 }, (_, i) => (
        <Box key={i} size={[STAIRS.x2 - STAIRS.x1, (i + 1) * (FLOOR_H / 24), run / 24]} color={i % 2 ? '#8d939c' : '#979da6'}
          at={[(STAIRS.x1 + STAIRS.x2) / 2, ((i + 1) * (FLOOR_H / 24)) / 2, STAIRS.zBottom - (i + 0.5) * (run / 24)]} />
      ))}
      {[STAIRS.x1 + 0.04, STAIRS.x2 - 0.04].map((x) => (
        <group key={x}>
          <Box size={[0.06, 0.06, Math.hypot(run, FLOOR_H)]} color="#f59e0b" at={[x, FLOOR_H / 2 + 0.95, mid]} rotation={[slope, 0, 0]} />
          {[0, 0.2, 0.4, 0.6, 0.8, 1].map((f) => (
            <Box key={f} size={[0.04, 0.95, 0.04]} color="#334155" at={[x, FLOOR_H * f + 0.48, STAIRS.zBottom - run * f]} />
          ))}
          <Box size={[0.05, 0.05, run]} color="#f59e0b" at={[x, FLOOR_H + 1.05, mid]} />
        </group>
      ))}
      <Box size={[STAIRS.x2 - STAIRS.x1, 0.05, 0.05]} color="#f59e0b" at={[(STAIRS.x1 + STAIRS.x2) / 2, FLOOR_H + 1.05, STAIRS.zBottom]} />
      <Sign text="Stairs to data hall  ↑" width={1.5} at={[9.5, 3.1, -1.9]} />
    </group>
  )
}

function Lift({ onLift }) {
  const cx = (LIFT.x1 + LIFT.x2) / 2
  const cz = (LIFT.z1 + LIFT.z2) / 2
  return (
    <group>
      {[0, 1].map((level) => (
        <group key={level} position={[0, level * FLOOR_H, 0]}>
          <Box size={[0.06, 2.6, 2.3]} color="#9aa3af" metal={0.8} rough={0.3} at={[LIFT.x2 - 0.1, 1.3, cz]} />
          <Box size={[2, 0.05, 2.35]} color="#64748b" metal={0.6} at={[cx, 0.02, cz]} />
          <Box size={[0.08, 0.3, 2.4]} color="#1f2937" at={[LIFT.x1, 2.55, cz]} />
          <Sign text={`Lift · floor ${level + 1}`} width={0.9} at={[LIFT.x1 - 0.06, 2.55, cz]} turn={-PI / 2} />
          {/* call / floor buttons, inside the car */}
          <group position={[cx + 0.3, 1.4, LIFT.z2 - 0.12]} {...usable(`Lift: go to floor ${level ? 1 : 2}`, () => onLift(level ? 0 : 1))}>
            <Box size={[0.26, 0.42, 0.04]} color="#111827" at={[0, 0, 0]} />
            <Box size={[0.08, 0.08, 0.02]} color={level ? '#334155' : '#fbbf24'} basic at={[0, 0.09, -0.03]} />
            <Box size={[0.08, 0.08, 0.02]} color={level ? '#fbbf24' : '#334155'} basic at={[0, -0.09, -0.03]} />
          </group>
        </group>
      ))}
    </group>
  )
}

function Chair({ at, turn = 0 }) {
  return (
    <group position={at} rotation={[0, turn, 0]}>
      <Box size={[0.46, 0.07, 0.46]} color="#1f2937" at={[0, 0.48, 0]} />
      <Box size={[0.44, 0.55, 0.06]} color="#1f2937" at={[0, 0.82, -0.22]} />
      <Box size={[0.07, 0.42, 0.07]} color="#6b7280" metal={0.8} at={[0, 0.25, 0]} />
      <Box size={[0.5, 0.04, 0.07]} color="#374151" at={[0, 0.04, 0]} />
      <Box size={[0.07, 0.04, 0.5]} color="#374151" at={[0, 0.04, 0]} />
    </group>
  )
}

const Desk = ({ f, y = 0, color = '#8b6a47' }) => (
  <group>
    <Box size={[f.w, 0.05, f.d]} color={color} at={[f.x, y + 0.75, f.z]} />
    {[-1, 1].map((s) => <Box key={s} size={[0.06, 0.73, f.d - 0.1]} color="#111827" at={[f.x + s * (f.w / 2 - 0.1), y + 0.37, f.z]} />)}
  </group>
)

function Person({ at, turn = 0, shirt = '#1d4ed8' }) {
  return (
    <group position={at} rotation={[0, turn, 0]}>
      {[-0.09, 0.09].map((x) => <Box key={x} size={[0.13, 0.8, 0.15]} color="#1f2937" at={[x, 0.4, 0]} />)}
      <Box size={[0.42, 0.6, 0.24]} color={shirt} at={[0, 1.1, 0]} />
      {[-0.27, 0.27].map((x) => <Box key={x} size={[0.1, 0.56, 0.12]} color={shirt} at={[x, 1.1, 0]} />)}
      <mesh position={[0, 1.58, 0]} material={mat('#a9744f', { rough: 0.9, metal: 0 })}><sphereGeometry args={[0.13, 16, 12]} /></mesh>
    </group>
  )
}

const statusLines = (hall) => [
  [`NOC · ${hall.issues.length ? `${hall.issues.length} open alarms` : 'all systems healthy'}`, hall.issues.length ? '#fca5a5' : '#86efac'],
  ...hall.issues.slice(0, 9).map((i) => [`${i.device || 'plant'}: ${i.text}`, i.severity === 'critical' ? '#f87171' : '#fbbf24']),
]

function Rooms({ hall, level, onBadge, onDesk, onStore, onTickets }) {
  const f = (kind, i = 0) => FURNITURE.filter((x) => x.kind === kind && x.level === level)[i]
  const y = level * FLOOR_H
  const watts = hall.devices.reduce((n, d) => n + d.watts, 0)
  if (level === 0) {
    const reception = f('reception')
    const spares = Object.entries(hall.stock).filter(([, n]) => n > 0)
    const dockBoxes = hall.tickets.filter((t) => t.status === 'at-dock')
    return (
      <group>
        {/* reception */}
        <group {...usable(hall.badge ? 'Reception' : 'Sign in and collect your visitor badge', onBadge)}>
          <Box size={[reception.w, 1.05, reception.d]} color="#334155" at={[reception.x, 0.53, reception.z]} />
          <Box size={[reception.w + 0.12, 0.06, reception.d + 0.12]} color="#e7e5e4" at={[reception.x, 1.09, reception.z]} />
          <Box size={[0.16, 0.02, 0.22]} color={hall.badge ? '#64748b' : '#22c55e'} basic at={[reception.x - 0.5, 1.14, reception.z + 0.1]} />
          <Sign text={hall.badge ? 'Reception · badge issued' : 'Reception · collect badge here'} width={1.7}
            at={[reception.x, 0.7, reception.z + reception.d / 2 + 0.01]} color={hall.badge ? '#86efac' : '#fde68a'} />
        </group>
        <Person at={[reception.x + 0.4, 0, reception.z - 0.75]} shirt="#0f766e" />
        <Box size={[0.3, 0.22, 0.05]} color="#0b0f16" at={[reception.x + 0.6, 1.23, reception.z - 0.1]} />
        {[6.9, 8, 9.1].map((z) => <Chair key={z} at={[-3.8, 0, z]} turn={PI / 2} />)}
        <Box size={[0.4, 0.6, 0.4]} color="#57534e" at={[4.4, 0.3, 11.4]} />
        <mesh position={[4.4, 1, 11.4]} material={mat('#166534', { rough: 0.9, metal: 0 })}><coneGeometry args={[0.35, 0.9, 8]} /></mesh>
        {/* security desk: the guard watches the camera wall */}
        <Desk f={f('security-desk')} color="#374151" />
        <Screen at={[-3.95, 1.1, 5]} size={[0.5, 0.3]} lines={[['CCTV · hall', '#7dd3fc'], [hall.badge ? 'visitor badged' : 'visitor at door', '#86efac']]} />
        <Screen at={[-3.3, 1.1, 5]} size={[0.5, 0.3]} lines={[['Access log', '#7dd3fc'], [`${hall.issues.length} alarms`, hall.issues.length ? '#fca5a5' : '#86efac']]} />
        <Person at={[-4.6, 0, 4.7]} shirt="#111827" />
        <Sign text="Security" width={0.8} at={[-3.6, 2.4, 4.09]} />
        <Sign text="Authorised personnel only · badge required" width={2.4} at={[0, 2.75, 4.09]} color="#fde68a" />
        <Sign text="← Parts store & dock" width={1.6} at={[-9.5, 2.75, 3.9]} turn={PI} />
        <Sign text="Staging room" width={1.2} at={[9.5, 2.75, 3.9]} turn={PI} />
        <Sign text="Power room" width={1.2} at={[-8, 2.75, 1.09]} />
        <Sign text="Cooling plant" width={1.2} at={[3, 2.75, 1.09]} />
        <Sign text="Stairs & lift → data hall (floor 2)" width={2.2} at={[11, 2.9, 1.09]} />
        {/* parts store: shelves with one box per spare */}
        {[0, 1].map((n) => {
          const s = f('shelf', n)
          return (
            <group key={n} {...usable('Parts store: see the spares', onStore)}>
              {[-1, 0, 1].map((i) => <Box key={i} size={[0.06, 2, s.d]} color="#64748b" metal={0.7} at={[s.x + i * (s.w / 2 - 0.05), 1, s.z]} />)}
              {[0.3, 0.95, 1.6].map((h) => <Box key={h} size={[s.w, 0.04, s.d]} color="#94a3b8" metal={0.6} at={[s.x, h, s.z]} />)}
              {spares.slice(n * 9, n * 9 + 9).map(([key, count], i) => (
                <group key={key} position={[s.x - 1.15 + (i % 3) * 1.15, 0.47 + Math.floor(i / 3) * 0.65, s.z]}>
                  <Box size={[Math.min(0.9, 0.3 + count * 0.12), 0.28, 0.42]} color="#b08850" rough={0.9} metal={0} at={[0, 0, 0]} />
                  <Sign text={`${key.split(':').slice(0, 2).join(' ').replace('any cable', 'cable')} ×${count}`} width={0.6} bg="#f5f0e6" color="#111827" at={[0, 0, -0.22]} turn={PI} />
                </group>
              ))}
            </group>
          )
        })}
        <Sign text="Spare parts" width={1.3} at={[-9, 2.45, 8.2]} turn={PI} />
        {/* loading dock */}
        <group {...usable('Loading dock: receive shipments', onTickets)}>
          <Box size={[1.6, 0.14, 2.2]} color="#8b6a47" at={[-12.9, 0.07, 6.4]} />
          {dockBoxes.map((t, i) => (
            <group key={t.id} position={[-12.9, 0.42 + i * 0.5, 5.9 + (i % 2) * 0.7]}>
              <Box size={[0.8, 0.5, 0.6]} color="#c89b62" rough={0.95} metal={0} at={[0, 0, 0]} />
              <Sign text={`${t.vendor} ${t.slot}`} width={0.55} bg="#f5f0e6" color="#111827" at={[0.41, 0, 0]} turn={PI / 2} />
            </group>
          ))}
          <Box size={[0.06, 2.8, 2.8]} color="#475569" metal={0.6} at={[-13.9, 1.4, 6.4]} />
          {[0.5, 1, 1.5, 2, 2.5].map((h) => <Box key={h} size={[0.07, 0.04, 2.8]} color="#1f2937" at={[-13.89, h, 6.4]} />)}
          <Sign text={dockBoxes.length ? `Loading dock · ${dockBoxes.length} delivery waiting` : 'Loading dock'} width={2}
            at={[-13.85, 3.05, 6.4]} turn={PI / 2} color={dockBoxes.length ? '#86efac' : '#e2e8f0'} />
        </group>
        {[[-13.1, 8.6, 0.8], [-13.2, 9.7, 0.6], [-12.2, 10.8, 0.9]].map(([x, z, s]) => (
          <Box key={z} size={[s, s, s]} color="#a8814f" rough={0.95} metal={0} at={[x, s / 2, z]} />
        ))}
        {/* staging bench */}
        <group {...usable('Staging bench: open the workstation', onDesk)}>
          <Desk f={f('staging')} />
          <Screen at={[9, 1.14, 10.55]} turn={PI} lines={[['Staging console', '#7dd3fc'], ['click to open', '#86efac']]} />
          <Box size={[0.5, 0.12, 0.4]} color="#1f2937" at={[10.3, 0.84, 10.4]} />
        </group>
        <Chair at={[9.3, 0, 9.5]} />
        {/* power room: switchgear and batteries */}
        {[-7.5, -6.2, -4.9, -3.6].map((z, i) => (
          <group key={z}>
            <Box size={[0.8, 2.2, 1.2]} color="#94a3b8" metal={0.6} at={[-13.3, 1.1, z]} />
            <Box size={[0.02, 0.5, 0.7]} color="#111827" at={[-12.89, 1.6, z]} />
            <Box size={[0.02, 0.07, 0.07]} color={hall.utility || i ? '#22c55e' : '#ef4444'} basic at={[-12.88, 1.1, z + 0.35]} />
          </group>
        ))}
        <Sign text="Main switchgear · ATS" width={1.8} at={[-12.86, 2.45, -5.5]} turn={PI / 2} />
        {Array.from({ length: 6 }, (_, i) => (
          <group key={i} position={[-6.9 + i * 0.76, 0, -11.3]}>
            <Box size={[0.7, 1.9, 0.75]} color="#1e293b" metal={0.5} at={[0, 0.95, 0]} />
            {[0.4, 0.8, 1.2, 1.6].map((h) => <Box key={h} size={[0.55, 0.04, 0.02]} color="#475569" at={[0, h, 0.39]} />)}
          </group>
        ))}
        <Sign text="UPS battery cabinets" width={1.8} at={[-5, 2.2, -11.2]} />
        {/* cooling plant pipes */}
        {[-8, -6.6, -5.2, -3.8].map((z, i) => (
          <group key={z} position={[6.8, 0, z]}>
            <Box size={[0.8, 0.5, 0.8]} color="#374151" at={[0, 0.25, 0]} />
            <mesh position={[0, 0.8, 0]} material={mat(i % 2 ? '#2563eb' : '#dc2626', { metal: 0.6, rough: 0.4 })}><cylinderGeometry args={[0.3, 0.3, 0.6, 16]} /></mesh>
          </group>
        ))}
        {[[2.7, '#2563eb'], [3.1, '#dc2626']].map(([h, c]) => (
          <group key={c}>
            <mesh position={[3.2, h, -8.6]} rotation={[0, 0, PI / 2]} material={mat(c, { metal: 0.6, rough: 0.4 })}><cylinderGeometry args={[0.11, 0.11, 9, 12]} /></mesh>
          </group>
        ))}
        <Sign text="Chilled water plant" width={1.8} at={[1.6, 2.35, -11.9]} />
      </group>
    )
  }
  const cart = f('crash-cart')
  const hot = hall.inlet_c >= 30
  return (
    <group>
      {/* NOC: desks, chairs, monitors and the video wall */}
      {[0, 1].map((n) => {
        const d = f('noc-desk', n)
        return (
          <group key={n}>
            <Desk f={d} y={y} color="#475569" />
            <group {...usable('NOC desk: open the workstation', onDesk)}>
              {[-1.2, 0, 1.2].map((x, i) => (
                <group key={x}>
                  <Screen at={[d.x + x, y + 1.13, d.z + 0.2]} turn={PI}
                    lines={i === 1 ? statusLines(hall) : i === 0
                      ? [['Terminal', '#7dd3fc'], ['$ ssh root@10.40.0.11', '#86efac'], ['click to sit down', '#94a3b8']]
                      : [['Vendor cases', '#7dd3fc'], ...hall.tickets.slice(-6).map((t) => [`${t.id} ${t.status}`]), ...(hall.tickets.length ? [] : [['none open', '#94a3b8']])]} />
                  <Box size={[0.44, 0.02, 0.16]} color="#111827" at={[d.x + x, y + 0.79, d.z - 0.12]} />
                </group>
              ))}
            </group>
            {[-1.2, 0, 1.2].map((x) => <Chair key={x} at={[d.x + x, y, d.z - 0.75]} />)}
          </group>
        )
      })}
      <Person at={[12.4, y, 6.6]} shirt="#7c3aed" />
      <group position={[11, y, 11.88]} rotation={[0, PI, 0]}>
        <Screen at={[-1.45, 2, 0]} size={[2.7, 1.5]} lines={statusLines(hall)} />
        <Screen at={[1.45, 2, 0]} size={[2.7, 1.5]} lines={[
          ['Facility', '#7dd3fc'], [`IT load ${(watts / 1000).toFixed(1)} kW`], [`Inlet ${hall.inlet_c} C`, hot ? '#f87171' : '#86efac'],
          [`Utility ${hall.utility ? 'normal' : 'LOST'}`, hall.utility ? '#86efac' : '#f87171'],
          [`Generator ${hall.generator_running ? 'running' : 'standby'}`], [`Internet path ${hall.wan_up ? 'up' : 'DOWN'}`, hall.wan_up ? '#86efac' : '#f87171'],
          [`Shift score ${hall.score}`, '#fde68a']]} />
      </group>
      <Sign text="Network operations centre" width={2.4} at={[11, y + 2.9, -1.72]} />
      <Sign text="Data hall →" width={1.2} at={[8.09, y + 2.6, 5.7]} turn={PI / 2} />
      <Sign text="← Data hall      NOC via the walkway →" width={2.8} at={[10.6, y + 2.1, -11.9]} />
      {/* data hall: cold aisle containment, cable trays, signs */}
      <group>
        <Box size={[6.4, 0.04, 3]} color="#bae6fd" at={[-2.6, y + 2.45, 0]} opacity={0.14} />
        {[-5.8, -2.6, 0.6].map((x) => <Box key={x} size={[0.07, 0.07, 3]} color="#64748b" metal={0.7} at={[x, y + 2.45, 0]} />)}
        {[-1, 1].map((s) => <Box key={s} size={[6.4, 0.07, 0.07]} color="#64748b" metal={0.7} at={[-2.6, y + 2.45, s * 1.5]} />)}
        {[-5.8, 0.6].flatMap((x) => [-1, 1].map((s) => <Box key={`${x}${s}`} size={[0.07, 2.45, 0.07]} color="#64748b" metal={0.7} at={[x, y + 1.22, s * 1.5]} />))}
        <Sign text={`Cold aisle · inlet ${hall.inlet_c} °C`} width={1.1} at={[0.66, y + 2.66, 0]} turn={PI / 2} color={hot ? '#fca5a5' : '#7dd3fc'} />
        {Array.from({ length: 10 }, (_, i) => <Box key={i} size={[0.56, 0.008, 0.56]} color={hot ? '#7f1d1d' : '#1e3a5f'} at={[0.3 - i * 0.6, y + 0.006, 0]} />)}
        {Array.from({ length: 9 }, (_, i) => <Box key={i} size={[0.56, 0.008, 0.56]} color="#8b8276" at={[0 - i * 0.66, y + 0.006, -3.5]} />)}
        <Sign text="Hot aisle" width={1} at={[0.9, y + 2.5, -3.5]} turn={PI / 2} color="#fdba74" />
        <Sign text="A · GPU" width={0.6} at={[0.34, y + 2.3, -2]} turn={PI / 2} />
        <Sign text="B · compute + storage" width={0.9} at={[0.34, y + 2.3, 2]} turn={PI / 2} />
        <Sign text="N · network" width={0.8} at={[0.34, y + 2.3, -7.5]} turn={PI / 2} />
        {[[-2.6, -3], [-2.6, -5.6], [-7, -5.6]].map(([x, z]) => (
          <group key={`${x}${z}`}>
            {[-0.2, 0.2].map((o) => <Box key={o} size={[10, 0.03, 0.03]} color="#eab308" at={[x, y + 2.5, z + o]} />)}
            {Array.from({ length: 20 }, (_, i) => <Box key={i} size={[0.03, 0.02, 0.42]} color="#a16207" at={[x - 4.75 + i * 0.5, y + 2.49, z]} />)}
          </group>
        ))}
      </group>
      {/* crash cart */}
      <group {...usable('Crash cart: open the workstation', onDesk)}>
        <Box size={[cart.w, 0.04, cart.d]} color="#64748b" metal={0.7} at={[cart.x, y + 0.9, cart.z]} />
        <Box size={[cart.w, 0.04, cart.d]} color="#64748b" metal={0.7} at={[cart.x, y + 0.45, cart.z]} />
        {[-1, 1].flatMap((a) => [-1, 1].map((b) => <Box key={`${a}${b}`} size={[0.035, 0.9, 0.035]} color="#334155" at={[cart.x + a * 0.32, y + 0.45, cart.z + b * 0.25]} />))}
        <Screen at={[cart.x, y + 1.18, cart.z]} turn={PI / 2} size={[0.42, 0.28]} lines={[['Crash cart', '#7dd3fc'], ['click to connect', '#86efac']]} />
      </group>
      {/* carrier meet-me frame */}
      <Box size={[0.3, 1.8, 2.4]} color="#1f2937" at={[-13.7, y + 1.2, -7.5]} />
      {Array.from({ length: 36 }, (_, i) => <Box key={i} size={[0.02, 0.04, 0.04]} color={i % 5 ? '#facc15' : '#38bdf8'} basic at={[-13.54, y + 0.6 + Math.floor(i / 12) * 0.45, -8.5 + (i % 12) * 0.18]} />)}
      <Sign text="Meet-me frame · carrier fibre" width={1.9} at={[-13.5, y + 2.4, -7.5]} turn={PI / 2} />
      <Sign text="Meet-me room" width={1.3} at={[-11.5, y + 2.7, -9]} turn={PI / 2} />
      {[['carrier A', -11], ['carrier B', -6.6]].map(([name, z]) => (
        <group key={name}>
          <Box size={[0.5, 1.6, 0.5]} color="#0f172a" metal={0.5} at={[-13.4, y + 0.8, z]} />
          <Sign text={name} width={0.45} at={[-13.13, y + 1.4, z]} turn={PI / 2} />
        </group>
      ))}
      {/* fire suppression cylinders and extinguisher */}
      {[0, 1, 2, 3].map((i) => <mesh key={i} position={[-13.5, y + 0.75, 8 + i * 0.5]} material={mat('#b91c1c', { metal: 0.5, rough: 0.4 })}><cylinderGeometry args={[0.18, 0.18, 1.5, 14]} /></mesh>)}
      <Sign text="FM-200 fire suppression" width={1.8} at={[-13.88, y + 2, 8.75]} turn={PI / 2} color="#fecaca" bg="#7f1d1d" />
    </group>
  )
}

/** Parking, facade, generator yard and sky seen before walking in. */
export function Outside() {
  const trees = useMemo(() => [-13, -9, 9, 13].flatMap((x) => [14.5, 20.5].map((z) => [x, z])), [])
  return (
    <group {...AUTO}>
      <Floor size={[60, 30]} at={[0, -0.02, 27]} base="#3f444c" line="#41464f" tile={2} rough={1} />
      <Box size={[3.2, 0.02, 10]} color="#a8a29e" at={[0, 0, 17]} />
      {[-7.5, -5, -2.5, 2.5, 5, 7.5].map((x) => <Box key={x} size={[0.08, 0.01, 3]} color="#f8fafc" basic at={[x, 0.005, 19]} />)}
      {[[-6.2, '#b91c1c'], [3.8, '#1d4ed8'], [6.2, '#e5e7eb']].map(([x, c]) => (
        <group key={x} position={[x, 0, 19]}>
          <Box size={[1.7, 0.55, 2.9]} color={c} metal={0.6} rough={0.3} at={[0, 0.55, 0]} />
          <Box size={[1.5, 0.45, 1.5]} color="#1e293b" metal={0.8} rough={0.2} at={[0, 1.02, -0.15]} />
          {[-0.85, 0.85].flatMap((a) => [-0.95, 0.95].map((b) => <mesh key={`${a}${b}`} position={[a, 0.3, b]} rotation={[0, 0, PI / 2]} material={mat('#0b0f16')}><cylinderGeometry args={[0.3, 0.3, 0.18, 14]} /></mesh>))}
        </group>
      ))}
      {/* facade: first-floor windows, canopy and name */}
      <Box size={[28.3, 3.7, 0.12]} color="#64748b" at={[0, FLOOR_H + 1.75, 12.1]} />
      {Array.from({ length: 11 }, (_, i) => -12.5 + i * 2.5).map((x) => (
        <group key={x}>
          <Box size={[1.7, 1.4, 0.04]} color="#7dd3fc" metal={0.9} rough={0.1} at={[x, FLOOR_H + 1.8, 12.19]} />
          {Math.abs(x) > 3 && <Box size={[1.7, 1.3, 0.04]} color="#38bdf8" metal={0.9} rough={0.1} at={[x, 1.8, 12.11]} />}
        </group>
      ))}
      <Box size={[4.6, 0.14, 1.6]} color="#334155" metal={0.6} at={[0, 2.9, 12.8]} />
      {[-2.1, 2.1].map((x) => <Box key={x} size={[0.1, 2.9, 0.1]} color="#94a3b8" metal={0.8} at={[x, 1.45, 13.5]} />)}
      <Sign text="NORTHWIND  AI  DATA CENTER" width={8} at={[0, FLOOR_H + 0.55, 12.22]} color="#f8fafc" bg="#0f172a" />
      <Sign text="Visitor entrance · report to reception" width={2.6} at={[0, 2.62, 12.2]} color="#fde68a" />
      <Box size={[28.4, 0.3, 24.4]} color="#334155" at={[0, FLOOR_H + 3.8, 0]} />
      {trees.map(([x, z]) => (
        <group key={`${x}${z}`} position={[x, 0, z]}>
          <Box size={[0.22, 1.1, 0.22]} color="#713f12" at={[0, 0.55, 0]} />
          <mesh position={[0, 1.9, 0]} material={mat('#166534', { rough: 1, metal: 0 })}><coneGeometry args={[0.8, 2, 9]} /></mesh>
        </group>
      ))}
      {Array.from({ length: 29 }, (_, i) => <Box key={i} size={[0.07, 1.8, 0.07]} color="#475569" at={[-14 + i, 0.9, 23]} />)}
      {[0.6, 1.5].map((h) => <Box key={h} size={[28, 0.05, 0.05]} color="#475569" at={[0, h, 23]} />)}
    </group>
  )
}

/** One floor: walls, floor finish, ceiling lights and everything standing in the rooms. */
export function Level({ hall, level, onBadge, onDesk, onStore, onTickets }) {
  return (
    <group>
      <Walls level={level} />
      <Instances items={LIGHTS[level]} size={LIGHT_SIZE} color="#f8fafc" basic />
      {level === 0 ? (
        <Floor size={[28, 24]} at={[0, 0, 0]} base="#8f8a82" line="#6f6a63" tile={1.2} />
      ) : (
        <mesh rotation={[PI / 2, 0, 0]} position={[0, FLOOR_H + 3.4, 0]} material={mat('#8d949f', { basic: true })}>
          <planeGeometry args={[28, 24]} />
        </mesh>
      )}
      <Rooms hall={hall} level={level} onBadge={onBadge} onDesk={onDesk} onStore={onStore} onTickets={onTickets} />
    </group>
  )
}

/** Stairs, lift and the slab between the floors (seen from both). */
export function Core({ onLift }) {
  const slab = [ // [x1, x2, z1, z2], leaving the stair opening
    [-14, STAIRS.x1, -12, 12], [STAIRS.x2, 14, -12, 12], [STAIRS.x1, STAIRS.x2, -12, STAIRS.zTop], [STAIRS.x1, STAIRS.x2, STAIRS.zBottom, 12],
  ]
  return (
    <group>
      {slab.map(([x1, x2, z1, z2]) => (
        <group key={`${x1}${z1}`}>
          <Box size={[x2 - x1, 0.1, z2 - z1]} color="#3f4652" rough={0.95} metal={0} at={[(x1 + x2) / 2, FLOOR_H - 0.056, (z1 + z2) / 2]} />
          <Floor size={[x2 - x1, z2 - z1]} at={[(x1 + x2) / 2, FLOOR_H, (z1 + z2) / 2]} base="#9ca3af" line="#6b7280" />
          <mesh rotation={[PI / 2, 0, 0]} position={[(x1 + x2) / 2, FLOOR_H - 0.11, (z1 + z2) / 2]} material={mat('#a7aaae', { basic: true })}>
            <planeGeometry args={[x2 - x1, z2 - z1]} />
          </mesh>
        </group>
      ))}
      <Rails />
      <Lift onLift={onLift} />
    </group>
  )
}

export const plantY = (id) => (PLANT[id].level || 0) * FLOOR_H
