/* eslint-disable react/no-unknown-property -- react-three-fiber elements */
// Finishing detail of the building: reflections, contact shadows, perforated tiles, floor marking,
// safety signage, extinguishers, cameras and the overhead services of the data hall. Everything is
// generated here (no downloaded assets) and most of it is left out in low graphics.
import { useEffect, useMemo } from 'react'
import { useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import { Box, Instances, Sign, mat, useCanvasTexture } from './aiHallKit'
import { DOORS, FLOOR_H, FURNITURE, PLANT, RACK, RACKS, U } from './aiHallLayout'

const PI = Math.PI

/** Soft studio reflections computed on the GPU, so metal and glass stop reading as flat colour. */
export function Reflections({ strength = 0.4 }) {
  const gl = useThree((s) => s.gl)
  const scene = useThree((s) => s.scene)
  useEffect(() => {
    const pmrem = new THREE.PMREMGenerator(gl)
    const room = new RoomEnvironment()
    const target = pmrem.fromScene(room, 0.04)
    scene.environment = target.texture
    scene.environmentIntensity = strength
    return () => {
      scene.environment = null
      target.dispose()
      pmrem.dispose()
      room.dispose?.()
    }
  }, [gl, scene, strength])
  return null
}

/** Flat textured quads lying on the floor, all in one draw call. `items` are [x, y, z, w, d]. */
function Decals({ items, texture, opacity = 1 }) {
  const material = useMemo(() => new THREE.MeshBasicMaterial({
    map: texture, transparent: true, opacity, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2,
  }), [texture, opacity])
  useEffect(() => () => material.dispose(), [material])
  const geometry = useMemo(() => new THREE.PlaneGeometry(1, 1).rotateX(-PI / 2), [])
  useEffect(() => () => geometry.dispose(), [geometry])
  const place = (mesh) => {
    if (!mesh) return
    const m = new THREE.Matrix4()
    items.forEach(([x, y, z, w, d], i) => {
      m.makeScale(w, 1, d)
      m.setPosition(x, y, z)
      mesh.setMatrixAt(i, m)
    })
    mesh.instanceMatrix.needsUpdate = true
    mesh.computeBoundingSphere()
  }
  return <instancedMesh ref={place} args={[geometry, material, items.length]} raycast={() => null} />
}

const footprints = (level, empty) => [
  ...FURNITURE.filter((f) => f.level === level).map((f) => [f.x, f.z, f.w, f.d]),
  ...Object.values(PLANT).filter((p) => p.level === level).map((p) => [p.x, p.z, p.w, p.d]),
  ...(level === 1 ? RACKS.filter((r) => !empty.includes(r.id)).map((r) => [r.x, r.z, RACK.w + 0.06, RACK.d]) : []),
].map(([x, z, w, d]) => [x, level * FLOOR_H + 0.006, z, w * 1.5, d * 1.35])

/** Ambient-occlusion stand-in: a soft dark patch under everything that stands on the floor. */
function Shadows({ level, empty }) {
  const tex = useCanvasTexture((g, w, h) => {
    const r = g.createRadialGradient(w / 2, h / 2, w * 0.2, w / 2, h / 2, w / 2)
    r.addColorStop(0, 'rgba(0,0,0,0.55)')
    r.addColorStop(1, 'rgba(0,0,0,0)')
    g.fillStyle = r
    g.fillRect(0, 0, w, h)
  }, 128, 128, 'contact-shadow')
  const items = useMemo(() => footprints(level, empty), [level, empty])
  return <Decals items={items} texture={tex} />
}

function PerforatedTiles() {
  const tex = useCanvasTexture((g, w, h) => {
    g.fillStyle = '#c7ced8'
    g.fillRect(0, 0, w, h)
    g.strokeStyle = '#5b6472'
    g.lineWidth = 4
    g.strokeRect(0, 0, w, h)
    g.fillStyle = '#20252e'
    for (let y = 16; y < h - 12; y += 12) for (let x = 16; x < w - 12; x += 12) g.fillRect(x, y, 6, 6)
  }, 128, 128, 'perforated')
  const items = useMemo(() => Array.from({ length: 20 }, (_, i) => [
    0.3 - Math.floor(i / 2) * 0.6, FLOOR_H + 0.012, i % 2 ? 0.3 : -0.3, 0.58, 0.58,
  ]), [])
  return <Decals items={items} texture={tex} />
}

/** Front posts of the racks with their U numbers, one shared texture. */
function UNumbers({ empty }) {
  const tex = useCanvasTexture((g, w, h) => {
    g.fillStyle = '#11151d'
    g.fillRect(0, 0, w, h)
    g.fillStyle = '#cbd5e1'
    g.font = '600 15px ui-monospace, Menlo, monospace'
    g.textAlign = 'center'
    const step = h / 42
    for (let u = 1; u <= 42; u += 1) {
      g.fillText(String(u), w / 2, h - (u - 1) * step - 6)
      g.fillRect(0, h - u * step, w, 1)
    }
  }, 32, 1024, 'u-numbers')
  const material = useMemo(() => new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }), [tex])
  useEffect(() => () => material.dispose(), [material])
  return RACKS.filter((r) => !empty.includes(r.id)).flatMap((r) => [-1, 1].map((side) => (
    <mesh key={`${r.id}${side}`} material={material} raycast={() => null}
      position={[r.x + side * (RACK.w / 2 - 0.028), FLOOR_H + RACK.base + 21 * U, r.z + r.face * (RACK.d / 2 + 0.002)]}
      rotation={[0, r.face === 1 ? 0 : PI, 0]}>
      <planeGeometry args={[0.028, 42 * U]} />
    </mesh>
  )))
}

function Extinguisher({ at }) {
  return (
    <group position={at}>
      <mesh position={[0, 0.34, 0]} material={mat('#c81e1e', { metal: 0.45, rough: 0.35 })}><cylinderGeometry args={[0.09, 0.09, 0.52, 16]} /></mesh>
      <Box size={[0.05, 0.08, 0.05]} color="#111827" metal={0.8} at={[0, 0.64, 0]} />
      <Box size={[0.16, 0.02, 0.02]} color="#111827" at={[0.05, 0.68, 0]} />
      <Box size={[0.22, 0.22, 0.01]} color="#dc2626" basic at={[0, 1.15, -0.09]} />
      <Sign text="FIRE" width={0.2} at={[0, 1.15, -0.082]} bg="#b91c1c" color="#fff" />
    </group>
  )
}

const EXTINGUISHERS = [
  [[-4.85, 0, 10.6], [-4.85, 0, 2.5], [4.85, 0, 2.5], [-1.85, 0, -1], [7.85, 0, -8]],
  [[7.85, FLOOR_H, 2.6], [-13.85, FLOOR_H, 10.6], [13.85, FLOOR_H, 2]],
]

/** Exit sign over every door and a hazard-striped threshold on the floor. */
function Doorways({ level }) {
  const stripes = useCanvasTexture((g, w, h) => {
    g.fillStyle = '#facc15'
    g.fillRect(0, 0, w, h)
    g.fillStyle = '#111827'
    for (let x = -h; x < w; x += 28) { g.beginPath(); g.moveTo(x, h); g.lineTo(x + h, 0); g.lineTo(x + h + 14, 0); g.lineTo(x + 14, h); g.fill() }
  }, 256, 32, 'hazard')
  const doors = DOORS.filter((d) => d.level === level)
  const thresholds = useMemo(() => doors.filter((d) => d.axis === 'x').map((d) => [d.x, level * FLOOR_H + 0.008, d.z, d.w, 0.16]), [level]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <group>
      <Decals items={thresholds} texture={stripes} />
      {doors.map((d) => (
        <group key={d.id} position={[d.x, level * FLOOR_H + 2.68, d.z]} rotation={[0, d.axis === 'x' ? 0 : PI / 2, 0]}>
          {[-1, 1].map((s) => <Sign key={s} text="EXIT →" width={0.55} at={[0, 0, s * 0.11]} turn={s > 0 ? 0 : PI} bg="#15803d" color="#f0fdf4" />)}
        </group>
      ))}
    </group>
  )
}

const WARNINGS = [
  { level: 1, at: [7.9, 2, -7.4], turn: -PI / 2, text: 'ESD area · wrist strap required', bg: '#facc15' },
  { level: 1, at: [7.9, 1.6, -7.4], turn: -PI / 2, text: 'No food or drink in the data hall', bg: '#e2e8f0' },
  { level: 1, at: [-13.9, 2.1, -5.2], turn: PI / 2, text: 'Hearing protection in the hot aisle', bg: '#facc15' },
  { level: 0, at: [-13.9, 2.7, -8.6], turn: PI / 2, text: 'DANGER · arc flash · PPE required', bg: '#ef4444' },
  { level: 0, at: [-13.9, 2.7, -2.4], turn: PI / 2, text: 'Authorised electricians only', bg: '#facc15' },
  { level: 0, at: [-6, 2.2, 3.9], turn: PI, text: 'Badge in · no tailgating', bg: '#e2e8f0' },
]

/** Overhead services of the data hall: ceiling grid, power busway with tap-off boxes, fibre raceway. */
function Overhead() {
  const y = FLOOR_H
  const grid = useMemo(() => ({
    x: Array.from({ length: 23 }, (_, i) => [-13.2 + i * 1.2, y + 3.375, 0]),
    z: Array.from({ length: 19 }, (_, i) => [0, y + 3.376, -10.8 + i * 1.2]),
  }), [y])
  const taps = useMemo(() => RACKS.map((r) => [r.x, y + 2.93, r.z - r.face * 0.42]), [y])
  const hangers = useMemo(() => [-6, -4, -2, 0, 1].flatMap((x) => [-7.9, -2.42, 2.42].map((z) => [x, y + 3.2, z])), [y])
  return (
    <group>
      <Instances items={grid.x} size={GRID_X} color="#6b7280" basic />
      <Instances items={grid.z} size={GRID_Z} color="#6b7280" basic />
      {[-7.9, -2.42, 2.42].map((z) => <Box key={z} size={[9, 0.09, 0.14]} color="#ea580c" metal={0.6} rough={0.4} at={[-2.9, y + 3.03, z]} />)}
      <Instances items={taps} size={TAP} color="#374151" metal={0.7} />
      <Instances items={hangers} size={HANGER} color="#64748b" metal={0.8} />
      <Box size={[9, 0.1, 0.22]} color="#eab308" rough={0.55} at={[-2.9, y + 2.9, -4.4]} />
      <Box size={[0.22, 0.1, 6.6]} color="#eab308" rough={0.55} at={[1.5, y + 2.9, -4.4]} />
    </group>
  )
}
const GRID_X = [0.02, 0.01, 23.8]
const GRID_Z = [27.8, 0.01, 0.02]
const TAP = [0.22, 0.14, 0.2]
const HANGER = [0.015, 0.34, 0.015]

/** Yellow walkway lines along the aisles, ground floor corridor and dock. */
function FloorMarks({ level }) {
  if (level === 1) {
    return [-1.42, 1.42, -2.62, 2.62].map((z) => <Box key={z} size={[7, 0.004, 0.05]} color="#eab308" basic at={[-2.4, FLOOR_H + 0.008, z]} />)
  }
  return (
    <group>
      {[1.35, 3.65].map((z) => <Box key={z} size={[27, 0.004, 0.06]} color="#eab308" basic at={[0, 0.008, z]} />)}
      <Box size={[0.06, 0.004, 3.2]} color="#eab308" basic at={[-11.4, 0.008, 6.4]} />
    </group>
  )
}

const CAMERAS = [
  [[-4.6, 3.8, 4.4], [4.6, 3.8, 11.6], [-13.6, 3.8, 1.3], [13.6, 3.8, 1.3]],
  [[7.6, FLOOR_H + 3.3, -11.6], [-13.6, FLOOR_H + 3.3, -11.6], [7.6, FLOOR_H + 3.3, 11.6], [-13.6, FLOOR_H + 3.3, 11.6]],
]

export function Detail({ level, empty = '' }) {
  return (
    <group>
      <Shadows level={level} empty={empty} />
      <Doorways level={level} />
      {EXTINGUISHERS[level].map((at) => <Extinguisher key={at.join()} at={at} />)}
      {CAMERAS[level].map((at) => (
        <group key={at.join()} position={at}>
          <Box size={[0.16, 0.05, 0.16]} color="#e5e7eb" at={[0, 0.04, 0]} />
          <mesh material={mat('#0f172a', { metal: 0.9, rough: 0.1 })}><sphereGeometry args={[0.065, 12, 8]} /></mesh>
          <Box size={[0.012, 0.012, 0.012]} color="#ef4444" basic at={[0.05, -0.03, 0.05]} />
        </group>
      ))}
      {WARNINGS.filter((w) => w.level === level).map((w) => (
        <Sign key={w.text} text={w.text} width={1.5} turn={w.turn} bg={w.bg} color={w.bg === '#ef4444' ? '#fff' : '#111827'}
          at={[w.at[0], level * FLOOR_H + w.at[1], w.at[2]]} />
      ))}
      {level === 1 && <><PerforatedTiles /><UNumbers empty={empty} /><Overhead /></>}
      <FloorMarks level={level} />
    </group>
  )
}
