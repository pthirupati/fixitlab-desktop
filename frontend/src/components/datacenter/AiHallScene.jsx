/* eslint-disable react/no-unknown-property -- react-three-fiber elements */
import { useEffect, useMemo, useRef } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { ContextWatch } from './glRecovery'
import { applyLook, isTypingTarget } from './hallControls'
import {
  CABLE_COLOR, CHASSIS, DESK, EYE, NET_GEAR, PLANT, RACK, RACKS, ROOMS, U, WALLS,
  cablePath, inspectPose, partBox, portLocal, serverCenter, serverHeight, walkStep,
} from './aiHallLayout'

const LOOK = { sensitivity: 0.0042, yScale: 1, invertY: false }
const CLICK_SLOP = 5

/** Click that was not the end of a look-around drag. */
const pick = (fn) => (e) => {
  e.stopPropagation()
  if (e.delta > CLICK_SLOP) return
  fn()
}

function useCanvasTexture(draw, w, h, key) {
  const tex = useMemo(() => {
    const c = document.createElement('canvas')
    c.width = w
    c.height = h
    draw(c.getContext('2d'), w, h)
    const t = new THREE.CanvasTexture(c)
    t.colorSpace = THREE.SRGBColorSpace
    t.anisotropy = 4
    return t
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => tex.dispose(), [tex])
  return tex
}

function Sign({ text, position, rotation = [0, 0, 0], width = 1, color = '#e2e8f0', bg = '#0f172a' }) {
  const tex = useCanvasTexture((g, w, h) => {
    g.fillStyle = bg
    g.fillRect(0, 0, w, h)
    g.fillStyle = color
    g.textAlign = 'center'
    g.textBaseline = 'middle'
    let px = 64
    do { g.font = `600 ${px}px system-ui, sans-serif`; px -= 4 } while (g.measureText(text).width > w - 24 && px > 20)
    g.fillText(text, w / 2, h / 2)
  }, 512, 96, `${text}|${color}|${bg}`)
  return (
    <mesh position={position} rotation={rotation}>
      <planeGeometry args={[width, width * (96 / 512)]} />
      <meshBasicMaterial map={tex} toneMapped={false} />
    </mesh>
  )
}

function Box({ args, color, position, metal = 0.35, rough = 0.6, emissive, glow = 1, ...rest }) {
  return (
    <mesh position={position} {...rest}>
      <boxGeometry args={args} />
      <meshStandardMaterial color={color} metalness={metal} roughness={rough} emissive={emissive || '#000000'} emissiveIntensity={glow} />
    </mesh>
  )
}

const Led = ({ position, color, size = 0.012 }) => (
  <mesh position={position}>
    <boxGeometry args={[size, size, size]} />
    <meshBasicMaterial color={color} toneMapped={false} />
  </mesh>
)

function Rotor({ spin, radius, blades = 5, position, rotation }) {
  const ref = useRef(null)
  useFrame((_, dt) => { if (spin && ref.current) ref.current.rotation.z += Math.min(dt, 0.05) * 14 })
  return (
    <group position={position} rotation={rotation}>
      <mesh><ringGeometry args={[radius * 0.95, radius * 1.1, 24]} /><meshBasicMaterial color="#0b0f16" /></mesh>
      <group ref={ref}>
        {Array.from({ length: blades }, (_, i) => (
          <mesh key={i} rotation={[0, 0, (i * Math.PI * 2) / blades]} position={[0, 0, 0.002]}>
            <planeGeometry args={[radius * 1.8, radius * 0.28]} />
            <meshStandardMaterial color="#64748b" side={THREE.DoubleSide} />
          </mesh>
        ))}
      </group>
    </group>
  )
}

const PART_COLOR = { gpu: '#3f4a5a', cpu: '#9aa5b4', dimm: '#1f7a4a', drive: '#57606e', nic: '#2f855a', psu: '#7b8494', fan: '#1c222d' }

/** One replaceable part, with its recognisable shape. Removed parts leave an empty, clickable slot. */
function Part({ part, box, powered, selected, onPick }) {
  const [w, h, d] = box.size
  const failed = part.health !== 'ok'
  const click = pick(onPick)
  if (!part.present) {
    return (
      <group position={box.pos}>
        <mesh onClick={click} position={[0, -h / 2 + 0.006, 0]}>
          <boxGeometry args={[w, 0.008, d]} />
          <meshBasicMaterial color={selected ? '#38bdf8' : '#f97316'} wireframe />
        </mesh>
      </group>
    )
  }
  return (
    <group position={box.pos}>
      <mesh onClick={click}>
        <boxGeometry args={box.size} />
        <meshStandardMaterial color={selected ? '#38bdf8' : failed ? '#7f1d1d' : PART_COLOR[part.kind]}
          metalness={0.6} roughness={0.45} emissive={selected ? '#0c4a6e' : failed ? '#dc2626' : '#000000'} emissiveIntensity={failed ? 0.55 : 0.6} />
      </mesh>
      {part.kind === 'gpu' && Array.from({ length: 7 }, (_, i) => (
        <Box key={i} args={[0.005, 0.018, d * 0.92]} color="#b8c0cc" metal={0.8} rough={0.3} position={[-w / 2 + 0.012 + i * (w - 0.024) / 6, h / 2 + 0.009, 0]} />
      ))}
      {part.kind === 'cpu' && <Box args={[w * 0.7, 0.012, d * 0.7]} color="#d4af37" metal={0.9} rough={0.25} position={[0, h / 2 + 0.006, 0]} />}
      {part.kind === 'dimm' && <Box args={[w * 1.05, 0.006, d * 0.9]} color="#111827" position={[0, h / 2 + 0.003, 0]} />}
      {part.kind === 'fan' && <Rotor spin={powered && !failed} radius={w * 0.42} position={[0, h / 2 + 0.002, 0]} rotation={[-Math.PI / 2, 0, 0]} />}
      {(part.kind === 'drive' || part.kind === 'psu' || part.kind === 'nic') && (
        <>
          <Box args={[w * 0.55, 0.006, 0.012]} color="#111827" position={[0, h / 2 + 0.003, part.kind === 'drive' ? d / 2 - 0.012 : -d / 2 + 0.012]} />
          <Led position={[w * 0.32, h / 2 + 0.006, 0]} color={failed ? '#ef4444' : powered ? '#22c55e' : '#334155'} size={0.009} />
        </>
      )}
    </group>
  )
}

const statusColor = (s) => {
  if (s.status === 'no-power') return '#334155'
  if (s.status === 'off') return '#64748b'
  if (s.status === 'post-failed' || s.parts.some((p) => !p.present || p.health !== 'ok')) return '#f59e0b'
  return s.throttling ? '#f97316' : '#22c55e'
}

const BEZEL = { NVIDIA: '#8a7440', Dell: '#20242c', AMD: '#2a1d20' }

function Bezel({ server, height }) {
  const tex = useCanvasTexture((g, w, h) => {
    g.fillStyle = BEZEL[server.vendor] || '#222'
    g.fillRect(0, 0, w, h)
    g.fillStyle = 'rgba(0,0,0,0.45)'
    for (let y = 6; y < h - 6; y += 9) for (let x = 6 + ((y / 9) % 2) * 5; x < w - 6; x += 10) g.fillRect(x, y, 5, 5)
    g.fillStyle = '#0b0f16'
    g.fillRect(12, h - 46, 330, 36)
    g.fillStyle = '#f8fafc'
    g.font = '600 22px system-ui, sans-serif'
    g.fillText(`${server.vendor}  ${server.id}`, 22, h - 21)
  }, 512, 160, server.id)
  return (
    <mesh position={[0, 0, CHASSIS.d / 2 + 0.006]}>
      <planeGeometry args={[CHASSIS.w, height]} />
      <meshStandardMaterial map={tex} roughness={0.55} metalness={0.3} />
    </mesh>
  )
}

function Server({ server, pulled, selection, onSelect }) {
  const height = serverHeight(server)
  const pos = serverCenter(server, pulled)
  const powered = server.power === 'on'
  const selPart = selection?.server === server.id ? selection.part : null
  const wall = 0.008
  const choose = () => onSelect({ server: server.id })
  return (
    <group position={pos}>
      <Box args={[CHASSIS.w, wall, CHASSIS.d]} color="#8b95a5" metal={0.75} position={[0, -height / 2, 0]} onClick={pick(choose)} />
      {[-1, 1].map((s) => (
        <Box key={s} args={[wall, height, CHASSIS.d]} color="#6b7483" metal={0.7} position={[s * CHASSIS.w / 2, 0, 0]} onClick={pick(choose)} />
      ))}
      {!pulled && (
        <>
          <Box args={[CHASSIS.w, height, wall]} color="#3b4350" position={[0, 0, CHASSIS.d / 2 - 0.004]} onClick={pick(choose)} />
          <group onClick={pick(choose)}><Bezel server={server} height={height} /></group>
          <Led position={[CHASSIS.w / 2 - 0.03, height / 2 - 0.03, CHASSIS.d / 2 + 0.014]} color={statusColor(server)} size={0.02} />
        </>
      )}
      {/* Lid covers boards and cards; hot-swap bays stay reachable. */}
      {!server.lid_open && (
        <group onClick={pick(choose)}>
          <Box args={[CHASSIS.w - wall, wall, 0.53]} color="#aab2bf" metal={0.8} rough={0.35} position={[0, height / 2, -0.055]} />
          {pulled && <Sign text="Lid closed" width={0.24} position={[0, height / 2 + 0.006, -0.055]} rotation={[-Math.PI / 2, 0, 0]} />}
        </group>
      )}
      {pulled && (
        <>
          <Box args={[CHASSIS.w - 0.02, 0.004, 0.55]} color="#14532d" position={[0, -height / 2 + 0.007, -0.04]} />
          <Led position={[CHASSIS.w / 2 - 0.02, -height / 2 + 0.03, CHASSIS.d / 2 - 0.01]} color={statusColor(server)} size={0.018} />
        </>
      )}
      {/* Rear: port blocks */}
      <group>
        {server.cables.map((c) => {
          const sel = selection?.server === server.id && selection.cable === c.id
          return (
            <Box key={c.id} args={[0.045, 0.035, 0.02]} color={sel ? '#38bdf8' : c.connected ? CABLE_COLOR(c) : '#0b0f16'}
              position={portLocal(c, height)} onClick={pick(() => onSelect({ server: server.id, cable: c.id }))} />
          )
        })}
      </group>
      {pulled && server.parts.map((p) => (
        <Part key={p.id} part={p} box={partBox(p, height)} powered={powered} selected={selPart === p.id}
          onPick={() => onSelect({ server: server.id, part: p.id })} />
      ))}
      {!pulled && server.parts.filter((p) => p.kind === 'psu').map((p) => {
        const b = partBox(p, height)
        return (
          <Part key={p.id} part={p} box={{ pos: [b.pos[0], b.pos[1], -CHASSIS.d / 2 + 0.05], size: [0.068, 0.07, 0.09] }}
            powered={powered} selected={selPart === p.id} onPick={() => onSelect({ server: server.id, part: p.id })} />
        )
      })}
    </group>
  )
}

function Cable({ server, cable, pulled, selected, low, onSelect }) {
  const points = cablePath(server, cable, pulled)
  const key = `${cable.connected}|${pulled}|${low}`
  const geo = useMemo(() => {
    const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)), false, 'catmullrom', 0.1)
    const radius = cable.type === 'power' ? 0.011 : cable.type === 'infiniband' ? 0.008 : 0.005
    return new THREE.TubeGeometry(curve, low ? 24 : 72, radius, low ? 4 : 7, false)
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => geo.dispose(), [geo])
  const end = cable.connected ? null : points[points.length - 1]
  const click = pick(() => onSelect({ server: server.id, cable: cable.id }))
  return (
    <group>
      <mesh geometry={geo} onClick={click}>
        <meshStandardMaterial color={selected ? '#38bdf8' : CABLE_COLOR(cable)} roughness={0.55}
          emissive={selected ? '#0369a1' : '#000000'} />
      </mesh>
      {end && <Box args={[0.05, 0.035, 0.07]} color="#f97316" emissive="#7c2d12" position={end} onClick={click} />}
    </group>
  )
}

function Rack({ rack, hall }) {
  // Blanking panels on the front of the GPU racks wherever no server is mounted.
  const used = hall.servers.filter((s) => s.rack === rack.id).map((s) => [s.u, s.u + Math.round(serverHeight(s) / U)])
  const posts = [[-1, -1], [-1, 1], [1, -1], [1, 1]]
  const pdus = hall.pdus.filter((p) => p.rack === rack.id)
  return (
    <group position={[rack.x, 0, rack.z]}>
      {posts.map(([sx, sz]) => (
        <Box key={`${sx}${sz}`} args={[0.035, RACK.h, 0.035]} color="#141922" metal={0.7}
          position={[sx * (RACK.w / 2 - 0.018), RACK.h / 2, sz * (RACK.d / 2 - 0.018)]} />
      ))}
      <Box args={[RACK.w, 0.05, RACK.d]} color="#141922" position={[0, RACK.h, 0]} />
      <Box args={[RACK.w, 0.08, RACK.d]} color="#141922" position={[0, 0.04, 0]} />
      {[-1, 1].map((s) => <Box key={s} args={[0.012, RACK.h - 0.1, RACK.d - 0.06]} color="#1c2330" position={[s * RACK.w / 2, RACK.h / 2, 0]} />)}
      <Sign text={`Rack ${rack.id}`} width={0.4} position={[0, RACK.h + 0.09, RACK.d / 2]} />
      {pdus.map((p) => {
        const live = p.on && hall.ups.find((u) => u.feed === p.feed)?.online
        const x = (p.feed === 'A' ? -1 : 1) * 0.285
        return (
          <group key={p.id}>
            <Box args={[0.05, 1.7, 0.05]} color={p.feed === 'A' ? '#5b1a1a' : '#1a2a5b'} position={[x, 0.98, -RACK.d / 2 - 0.02]} />
            <Led position={[x, 1.86, -RACK.d / 2 - 0.05]} color={live ? '#22c55e' : '#ef4444'} size={0.025} />
          </group>
        )
      })}
      {rack.gpu && Array.from({ length: 14 }, (_, i) => i * 3 + 1).filter((u) => used.every(([a, b]) => u + 3 <= a || u >= b)).map((u) => (
        <group key={u} position={[0, RACK.base + (u + 0.5) * U, RACK.d / 2 - 0.05]}>
          <Box args={[CHASSIS.w + 0.03, U * 2.9, 0.012]} color="#262e3d" position={[0, 0, 0]} />
          <Box args={[0.3, 0.006, 0.004]} color="#0b0f16" position={[0, 0, 0.008]} />
        </group>
      ))}
      {!rack.gpu && Array.from({ length: 12 }, (_, i) => (
        <group key={i} position={[0, 0.22 + i * U * 3.4, 0]}>
          <Box args={[CHASSIS.w, U * 2.6, 0.8]} color={i % 4 === 3 ? '#2b3444' : '#222a36'} position={[0, 0, 0]} />
          <Led position={[0.19, 0, 0.406]} color="#22c55e" />
          <Led position={[0.16, 0, 0.406]} color="#38bdf8" />
          <Led position={[-0.19, 0, -0.406]} color="#f59e0b" />
        </group>
      ))}
    </group>
  )
}

function Plant({ hall, onSelect, selection }) {
  const units = [
    ...hall.ups.map((u) => ({ ...u, on: u.online, kind: 'ups' })),
    ...hall.pdus.map((u) => ({ ...u, kind: 'pdu' })),
    ...hall.cracs.map((u) => ({ ...u, on: u.running, kind: 'crac' })),
  ]
  return units.map((u) => {
    const p = PLANT[u.id]
    if (!p) return null
    const y = p.y ?? p.h / 2
    const sel = selection?.unit === u.id
    const front = u.kind === 'crac' ? [0, 0, p.d / 2] : [p.w / 2, 0, 0]
    const rot = u.kind === 'crac' ? [0, 0, 0] : [0, Math.PI / 2, 0]
    return (
      <group key={u.id} position={[p.x, y, p.z]} onClick={pick(() => onSelect({ unit: u.id }))}>
        <Box args={[p.w, p.h, p.d]} color={sel ? '#0e4f73' : u.kind === 'crac' ? '#cbd5e1' : '#374151'} position={[0, 0, 0]} />
        <Led position={[front[0] + (u.kind === 'crac' ? 0.8 : 0.02), p.h / 2 - 0.12, front[2] + (u.kind === 'crac' ? 0.02 : 0)]} color={u.on ? '#22c55e' : '#ef4444'} size={0.05} />
        {u.kind === 'crac' && [-0.45, 0.45].map((x) => <Rotor key={x} spin={u.on} radius={0.36} blades={7} position={[x, 0.25, p.d / 2 + 0.012]} />)}
        <Sign text={`${u.id}  ${u.on ? 'ON' : 'OFF'}`} width={u.kind === 'pdu' ? 0.46 : 0.8} color={u.on ? '#86efac' : '#fca5a5'}
          position={[front[0] + (u.kind === 'crac' ? 0 : 0.012), p.h / 2 + 0.14, front[2] + (u.kind === 'crac' ? 0.012 : 0)]} rotation={rot} />
      </group>
    )
  })
}

function NetworkRoom({ hall }) {
  const ports = {
    'ib-leaf': hall.servers.flatMap((s) => ['ib0', 'ib1', 'ib2', 'ib3'].map((n) => s.links[n])),
    mgmt: hall.servers.map((s) => s.links.eno1),
    oob: hall.servers.map((s) => s.bmc_reachable),
  }
  return (
    <group>
      {NET_GEAR.map((g) => (
        <group key={g.id} position={[g.x, 0, g.z]}>
          <Box args={[0.7, 2, 0.9]} color="#161c27" position={[0, 1, 0]} />
          <Box args={[0.6, 0.18, 0.02]} color="#2b3444" position={[0, 1.45, 0.46]} />
          {ports[g.id].map((up, i) => <Led key={i} position={[-0.26 + (i % 12) * 0.047, 1.47 - Math.floor(i / 12) * 0.05, 0.475]} color={up ? '#22c55e' : '#ef4444'} size={0.022} />)}
          <Sign text={g.label} width={0.68} position={[0, 2.15, 0.45]} />
        </group>
      ))}
      <Box args={[0.1, 1.6, 2.4]} color="#1f2937" position={[11.9, 1.3, 1]} />
      {Array.from({ length: 48 }, (_, i) => <Led key={i} position={[11.83, 0.75 + Math.floor(i / 12) * 0.3, 0 + (i % 12) * 0.17]} color={i % 5 ? '#facc15' : '#38bdf8'} size={0.04} />)}
      <Sign text="Meet-me frame (carrier fibre)" width={1.8} position={[11.82, 2.3, 1]} rotation={[0, -Math.PI / 2, 0]} />
      <Box args={[6, 0.04, 0.45]} color="#475569" position={[3.5, 2.48, -2.9]} />
      <Box args={[3.6, 0.04, 0.45]} color="#475569" position={[8.4, 2.48, -4]} />
    </group>
  )
}

function Building({ hall, onWorkstation }) {
  const hot = hall.inlet_c >= 30
  const floor = useCanvasTexture((g, w, h) => {
    g.fillStyle = '#8b93a1'
    g.fillRect(0, 0, w, h)
    g.strokeStyle = '#5b6372'
    g.lineWidth = 6
    g.strokeRect(0, 0, w, h)
    g.fillStyle = '#6b7280'
    for (let x = 24; x < w; x += 24) for (let y = 24; y < h; y += 24) g.fillRect(x, y, 3, 3)
  }, 128, 128, 'floor')
  floor.wrapS = floor.wrapT = THREE.RepeatWrapping
  floor.repeat.set(40, 32)
  return (
    <group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, -1.5]}>
        <planeGeometry args={[24, 19]} />
        <meshStandardMaterial map={floor} roughness={0.8} />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 3.2, -1.5]}>
        <planeGeometry args={[24, 19]} />
        <meshStandardMaterial color="#1a202b" roughness={1} />
      </mesh>
      {WALLS.map((w, i) => <Box key={i} args={[w.w, 3.2, w.d]} color={hot ? '#c9b5ad' : '#b8c0cc'} rough={0.9} metal={0} position={[w.x, 1.6, w.z]} />)}
      {[-9, -3, 3, 9].flatMap((x) => [-4, 0, 4].map((z) => (
        <mesh key={`${x}${z}`} position={[x, 3.18, z]} rotation={[Math.PI / 2, 0, 0]}>
          <planeGeometry args={[1.8, 0.18]} />
          <meshBasicMaterial color="#f8fafc" toneMapped={false} />
        </mesh>
      )))}
      {/* cold aisle tiles */}
      {Array.from({ length: 9 }, (_, i) => (
        <mesh key={i} rotation={[-Math.PI / 2, 0, 0]} position={[-2.4 + i * 0.6, 0.004, -1.15]}>
          <planeGeometry args={[0.55, 0.55]} />
          <meshBasicMaterial color={hot ? '#7f1d1d' : '#1e3a5f'} />
        </mesh>
      ))}
      <Sign text={`Inlet ${hall.inlet_c} °C`} width={1.3} position={[0, 2.75, -2]} color={hot ? '#fca5a5' : '#7dd3fc'} />
      <Sign text="Network / meet-me room  →" width={1.5} position={[5.92, 2.4, 0]} rotation={[0, -Math.PI / 2, 0]} />
      <Sign text="←  Power room" width={1.2} position={[-5.92, 2.4, 0]} rotation={[0, Math.PI / 2, 0]} />
      <Sign text="Cooling room" width={1.2} position={[0, 2.4, -5.92]} />
      <Sign text="Workstation" width={1.2} position={[0, 2.4, 3.92]} rotation={[0, Math.PI, 0]} />
      {/* desk */}
      <group position={[DESK.x, 0, DESK.z]} onClick={pick(onWorkstation)}>
        <Box args={[DESK.w, 0.05, DESK.d]} color="#7c5a3a" position={[0, 0.76, 0]} />
        {[-1, 1].map((s) => <Box key={s} args={[0.06, 0.74, DESK.d - 0.1]} color="#111827" position={[s * (DESK.w / 2 - 0.1), 0.37, 0]} />)}
        {[-0.65, 0, 0.65].map((x) => (
          <group key={x} position={[x, 1.08, 0.2]}>
            <Box args={[0.6, 0.38, 0.03]} color="#0b0f16" position={[0, 0, 0]} />
            <Sign text={x ? (x < 0 ? '$ ssh 10.40.0.11' : 'BMC console') : 'Click to sit down'} width={0.55} position={[0, 0, -0.017]} rotation={[0, Math.PI, 0]} color="#4ade80" bg="#020617" />
          </group>
        ))}
        <Box args={[0.5, 0.02, 0.18]} color="#1f2937" position={[0, 0.8, -0.18]} />
      </group>
    </group>
  )
}

/** First-person camera: WASD/arrows to walk, drag to look. With `focus` set the camera
 *  glides to the inspection pose instead. */
function Rig({ focus, teleport, enabled }) {
  const gl = useThree((s) => s.gl)
  const camera = useThree((s) => s.camera)
  const state = useRef({ ...ROOMS.hall.pose })
  const keys = useRef(new Set())
  const look = useMemo(() => new THREE.Vector3(), [])
  const goal = useMemo(() => new THREE.Vector3(), [])

  useEffect(() => { if (teleport.n) state.current = { ...ROOMS[teleport.room].pose } }, [teleport])

  useEffect(() => {
    const el = gl.domElement
    let last = null
    const down = (e) => { if (e.button === 0 || e.button === 2) last = [e.clientX, e.clientY] }
    const move = (e) => {
      if (!last) return
      const next = applyLook(state.current, -(e.clientX - last[0]), -(e.clientY - last[1]), LOOK)
      Object.assign(state.current, next)
      last = [e.clientX, e.clientY]
    }
    const up = () => { last = null }
    const kd = (e) => { if (!isTypingTarget(e.target) && !e.metaKey && !e.ctrlKey) keys.current.add(e.code) }
    const ku = (e) => keys.current.delete(e.code)
    const blur = () => { keys.current.clear(); last = null }
    el.addEventListener('pointerdown', down)
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('keydown', kd)
    window.addEventListener('keyup', ku)
    window.addEventListener('blur', blur)
    return () => {
      el.removeEventListener('pointerdown', down)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('keydown', kd)
      window.removeEventListener('keyup', ku)
      window.removeEventListener('blur', blur)
    }
  }, [gl])

  useFrame((_, rawDt) => {
    const dt = Math.min(rawDt, 0.1)
    const s = state.current
    if (focus) {
      camera.position.lerp(goal.fromArray(focus.pos), 1 - Math.exp(-dt * 8))
      camera.lookAt(look.fromArray(focus.look))
      return
    }
    if (enabled) {
      const k = keys.current
      const fwd = (k.has('KeyW') || k.has('ArrowUp') ? 1 : 0) - (k.has('KeyS') || k.has('ArrowDown') ? 1 : 0)
      const side = (k.has('KeyD') ? 1 : 0) - (k.has('KeyA') ? 1 : 0)
      s.yaw += ((k.has('ArrowLeft') ? 1 : 0) - (k.has('ArrowRight') ? 1 : 0)) * dt * 2
      if (fwd || side) {
        const speed = (k.has('ShiftLeft') ? 3.6 : 1.9) * dt / Math.hypot(fwd, side)
        const sin = Math.sin(s.yaw)
        const cos = Math.cos(s.yaw)
        const p = walkStep(s, (-sin * fwd + cos * side) * speed, (-cos * fwd - sin * side) * speed)
        s.x = p.x
        s.z = p.z
      }
    }
    camera.position.set(s.x, EYE, s.z)
    camera.rotation.set(s.pitch, s.yaw, 0, 'YXZ')
  })
  return null
}

/** Counts frames for the on-screen FPS readout and the automated soak. */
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

export default function AiHallScene({
  hall, selection, view, teleport, low, walking, glKey, onSelect, onWorkstation, onContextLost, onContextRestored, onFps,
}) {
  const selected = hall.servers.find((s) => s.id === selection?.server)
  const focus = selected && view !== 'walk' ? inspectPose(selected, view) : null
  const pulledId = focus && view === 'service' ? selected.id : null
  return (
    <Canvas key={glKey} dpr={low ? 1 : [1, 1.5]} gl={{ antialias: !low, powerPreference: 'high-performance' }}
      camera={{ fov: 62, near: 0.05, far: 40, position: [0, EYE, 2] }}>
      <ContextWatch onLost={onContextLost} onRestored={onContextRestored} />
      <color attach="background" args={['#0b0e14']} />
      <hemisphereLight args={['#e2e8f0', '#334155', 1.5]} />
      <directionalLight position={[3, 6, 4]} intensity={1.4} />
      {!low && <directionalLight position={[-5, 4, -6]} intensity={0.7} color="#bcd4ff" />}
      <Rig focus={focus} teleport={teleport} enabled={walking} />
      <FrameMeter onFps={onFps} />
      <Building hall={hall} onWorkstation={onWorkstation} />
      {RACKS.map((r) => <Rack key={r.id} rack={r} hall={hall} />)}
      {hall.servers.map((s) => (
        <Server key={s.id} server={s} pulled={s.id === pulledId} selection={selection} onSelect={onSelect} />
      ))}
      {pulledId && (
        <group position={[serverCenter(selected, true)[0], 0, serverCenter(selected, true)[2]]}>
          <Box args={[0.52, 0.04, 0.8]} color="#f59e0b" position={[0, 0.83, 0]} />
          <Box args={[0.08, 0.82, 0.08]} color="#374151" position={[0, 0.41, 0]} />
          <Box args={[0.6, 0.06, 0.7]} color="#374151" position={[0, 0.05, 0]} />
        </group>
      )}
      {hall.servers.flatMap((s) => (s.id === pulledId ? [] : s.cables.map((c) => (
        <Cable key={`${s.id}-${c.id}`} server={s} cable={c} pulled={false} low={low} onSelect={onSelect}
          selected={selection?.server === s.id && selection.cable === c.id} />
      ))))}
      <NetworkRoom hall={hall} />
      <Plant hall={hall} onSelect={onSelect} selection={selection} />
    </Canvas>
  )
}
