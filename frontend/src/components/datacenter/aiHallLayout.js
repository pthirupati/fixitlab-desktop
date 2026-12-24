// Geometry of the AI GPU hall: rooms, walls, racks, part and port positions, cable paths
// and walk collisions. Pure functions (metres, y up, racks face +z) so they are testable without WebGL.

export const EYE = 1.6
export const U = 0.04445
export const RACK = { w: 0.6, d: 1.0, h: 2.1, base: 0.1 }
export const CHASSIS = { w: 0.48, d: 0.86 }
export const SERVER_U = { 'dgx-01': 8, 'xe-01': 6, 'amd-01': 8 }

export const RACKS = [
  { id: 'A01', x: -1.3, z: -2, gpu: true },
  { id: 'A02', x: 1.3, z: -2, gpu: true },
  { id: 'A03', x: -2.6, z: -2 },
  { id: 'A04', x: -1.95, z: -2 },
  { id: 'A05', x: 1.95, z: -2 },
  { id: 'A06', x: 2.6, z: -2 },
]

export const ROOMS = {
  hall: { label: 'Server hall', pose: { x: 0, z: 2, yaw: 0, pitch: -0.08 } },
  rear: { label: 'Rack rear (hot aisle)', pose: { x: 0, z: -4.6, yaw: Math.PI, pitch: -0.12 } },
  network: { label: 'Network / meet-me room', pose: { x: 7, z: 0, yaw: -Math.PI / 2, pitch: -0.05 } },
  power: { label: 'Power room', pose: { x: -7, z: 0, yaw: Math.PI / 2, pitch: -0.05 } },
  cooling: { label: 'Cooling room', pose: { x: 0, z: -6.6, yaw: 0, pitch: -0.08 } },
  ops: { label: 'Workstation', pose: { x: 0, z: 4.8, yaw: Math.PI, pitch: -0.22 } },
}

/** Wall segments {x, z, w, d}. Gaps between segments are the doorways. */
export const WALLS = [
  // hall | network and hall | power, door at z -0.8..0.8
  { x: 6, z: -3.4, w: 0.12, d: 5.2 }, { x: 6, z: 2.4, w: 0.12, d: 3.2 },
  { x: -6, z: -3.4, w: 0.12, d: 5.2 }, { x: -6, z: 2.4, w: 0.12, d: 3.2 },
  // hall | cooling (z -6) and hall | workstation (z 4), door at x -0.8..0.8
  { x: -3.4, z: -6, w: 5.2, d: 0.12 }, { x: 3.4, z: -6, w: 5.2, d: 0.12 },
  { x: -3.4, z: 4, w: 5.2, d: 0.12 }, { x: 3.4, z: 4, w: 5.2, d: 0.12 },
  // outer shell
  { x: 9, z: -6, w: 6, d: 0.12 }, { x: 9, z: 4, w: 6, d: 0.12 }, { x: 12, z: -1, w: 0.12, d: 10 },
  { x: -9, z: -6, w: 6, d: 0.12 }, { x: -9, z: 4, w: 6, d: 0.12 }, { x: -12, z: -1, w: 0.12, d: 10 },
  { x: -6, z: -8.5, w: 0.12, d: 5 }, { x: 6, z: -8.5, w: 0.12, d: 5 }, { x: 0, z: -11, w: 12, d: 0.12 },
  { x: -6, z: 6, w: 0.12, d: 4 }, { x: 6, z: 6, w: 0.12, d: 4 }, { x: 0, z: 8, w: 12, d: 0.12 },
]

export const PLANT = {
  'UPS-A': { x: -11.3, z: -3, w: 0.9, d: 1.4, h: 1.9 },
  'UPS-B': { x: -11.3, z: -1, w: 0.9, d: 1.4, h: 1.9 },
  'PDU-A01-A': { x: -11.9, z: 1.0, w: 0.15, d: 0.5, h: 0.7, y: 1.1 },
  'PDU-A01-B': { x: -11.9, z: 1.7, w: 0.15, d: 0.5, h: 0.7, y: 1.1 },
  'PDU-A02-A': { x: -11.9, z: 2.4, w: 0.15, d: 0.5, h: 0.7, y: 1.1 },
  'PDU-A02-B': { x: -11.9, z: 3.1, w: 0.15, d: 0.5, h: 0.7, y: 1.1 },
  'CRAC-1': { x: -1.8, z: -10.3, w: 2, d: 1, h: 2.1 },
  'CRAC-2': { x: 1.8, z: -10.3, w: 2, d: 1, h: 2.1 },
}

export const NET_GEAR = [
  { id: 'ib-leaf', label: 'InfiniBand leaf switch', x: 9, z: -4.6 },
  { id: 'mgmt', label: 'Management switch', x: 10.4, z: -4.6 },
  { id: 'oob', label: 'Out-of-band switch', x: 7.6, z: -4.6 },
]
export const DESK = { x: 0, z: 7.1, w: 2.4, d: 0.8 }

const box = (c) => ({ minX: c.x - c.w / 2, maxX: c.x + c.w / 2, minZ: c.z - c.d / 2, maxZ: c.z + c.d / 2 })

export const COLLIDERS = [
  ...WALLS,
  ...RACKS.map((r) => ({ x: r.x, z: r.z, w: RACK.w, d: RACK.d })),
  ...Object.values(PLANT),
  ...NET_GEAR.map((g) => ({ x: g.x, z: g.z, w: 0.7, d: 0.9 })),
  DESK,
].map(box)

export const PLAYER_R = 0.22

export function blocked(x, z) {
  return x < -11.7 || x > 11.7 || z < -10.8 || z > 7.8 || COLLIDERS.some((c) => (
    x > c.minX - PLAYER_R && x < c.maxX + PLAYER_R && z > c.minZ - PLAYER_R && z < c.maxZ + PLAYER_R))
}

/** Move with wall sliding: each axis is applied only if it stays clear. Long steps are
 *  split so a slow frame cannot carry the player through a thin wall. */
export function walkStep(pos, dx, dz) {
  const n = Math.max(1, Math.ceil(Math.hypot(dx, dz) / 0.1))
  let { x, z } = pos
  for (let i = 0; i < n; i += 1) {
    if (!blocked(x + dx / n, z)) x += dx / n
    if (!blocked(x, z + dz / n)) z += dz / n
  }
  return { x, z }
}

export const rackOf = (server) => RACKS.find((r) => r.id === server.rack)
export const serverHeight = (server) => (SERVER_U[server.id] || 8) * U - 0.008

/** Centre of a server chassis: seated in its rack, or pulled out onto the service lift. */
export function serverCenter(server, pulled = false) {
  const r = rackOf(server)
  const h = serverHeight(server)
  if (pulled) return [r.x, 0.86 + h / 2, -0.8]
  return [r.x, RACK.base + (server.u - 1) * U + h / 2, r.z]
}

const spread = (i, n, width) => -width / 2 + (width / n) * (i + 0.5)

/** Position (relative to the chassis centre) and size of a part. */
export function partBox(part, height) {
  const floor = -height / 2
  const i = Number((part.id.match(/\d+$/) || [0])[0])
  switch (part.kind) {
    case 'drive':
      return { pos: [spread(i, 8, 0.44), floor + 0.05, 0.385], size: [0.048, 0.07, 0.09] }
    case 'fan':
      return { pos: [spread(i, 10, 0.46), floor + 0.065, 0.27], size: [0.042, 0.1, 0.07] }
    case 'gpu':
      return { pos: [spread(i % 4, 4, 0.45), floor + 0.055, i < 4 ? 0.15 : 0.01], size: [0.095, 0.08, 0.12] }
    case 'cpu':
      return { pos: [i ? 0.115 : -0.115, floor + 0.035, -0.15], size: [0.08, 0.05, 0.085] }
    case 'dimm': {
      const channel = 'ABCDEFGH'.indexOf(part.slot[0])
      const n = (channel % 4) * 2 + (Number(part.slot[1]) - 1)
      const offset = (n < 4 ? -0.1 + n * 0.014 : 0.058 + (n - 4) * 0.014)
      return { pos: [(channel < 4 ? -0.115 : 0.115) + offset, floor + 0.035, -0.15], size: [0.008, 0.05, 0.1] }
    }
    case 'nic': {
      const n = part.slot === 'eno1' ? 4 : Number(part.slot.slice(2))
      return { pos: [spread(n, 5, 0.42), floor + 0.05, -0.27], size: [0.06, 0.06, 0.08] }
    }
    case 'psu':
      return { pos: [spread(i, 6, 0.46), floor + 0.045, -0.375], size: [0.07, 0.07, 0.11] }
    default:
      return { pos: [0, 0, 0], size: [0.05, 0.05, 0.05] }
  }
}

/** Where a cable plugs into the rear of the chassis, relative to its centre. */
export function portLocal(cable, height) {
  const z = -CHASSIS.d / 2 - 0.012
  if (cable.type === 'power') return [spread(Number(cable.id.slice(3)), 6, 0.46), -height / 2 + 0.045, z]
  if (cable.type === 'bmc') return [0.2, height / 2 - 0.05, z]
  const n = cable.id === 'eno1' ? 4 : Number(cable.id.slice(2))
  return [spread(n, 5, 0.4) - 0.015, height / 2 - 0.05, z]
}

/** Polyline of a cable from the server port to where it goes. Unplugged cables hang
 *  from their far end down to the floor behind the rack. */
export function cablePath(server, cable, pulled = false) {
  const r = rackOf(server)
  const c = serverCenter(server, pulled)
  const local = portLocal(cable, serverHeight(server))
  const port = [c[0] + local[0], c[1] + local[1], c[2] + local[2]]
  const rear = r.z - RACK.d / 2 - 0.05
  const k = (Number((cable.id.match(/\d+$/) || [cable.type === 'bmc' ? 6 : 0])[0])) * 0.012
  let far
  if (cable.type === 'power') {
    const side = cable.to.endsWith('-A') ? -1 : 1
    far = [
      [r.x + side * 0.26, port[1] - 0.12, rear - 0.05],
      [r.x + side * 0.28, port[1] - 0.2, rear + 0.04],
    ]
  } else {
    const gear = NET_GEAR[cable.type === 'infiniband' ? 0 : cable.type === 'ethernet' ? 1 : 2]
    const tray = { infiniband: 2.75, ethernet: 2.65, bmc: 2.55 }[cable.type]
    far = [
      [port[0], port[1] + 0.05, rear - 0.08 - k],
      [r.x + 0.2 - k, tray, rear - 0.12 - k],
      [6, tray, -3 - k],
      [gear.x - 0.2 + k * 3, tray, gear.z + 0.5],
      [gear.x - 0.2 + k * 3, 1.5, gear.z + 0.48],
    ]
  }
  if (cable.connected) {
    return [port, [port[0], port[1], port[2] - 0.07], ...far]
  }
  const tail = far.slice(0, 2).reverse()
  return [...tail, [port[0], 0.5, rear - 0.2 - k], [port[0] + 0.05, 0.03, rear - 0.35 - k]]
}

export const CABLE_COLOR = (cable) => {
  if (cable.type === 'power') return cable.to.endsWith('-A') ? '#c0392b' : '#2563eb'
  return { infiniband: '#12b886', ethernet: '#e2e8f0', bmc: '#f2c200' }[cable.type]
}

/** Camera pose for looking at one server: 'service' from above with it pulled out,
 *  'rear' from the hot aisle. */
export function inspectPose(server, view) {
  if (view === 'rear') {
    const c = serverCenter(server)
    return { pos: [c[0], c[1] + 0.22, c[2] - 1.35], look: [c[0], c[1] - 0.03, c[2]] }
  }
  const c = serverCenter(server, true)
  return { pos: [c[0], c[1] + 0.98, c[2] + 0.55], look: [c[0], c[1], c[2] + 0.02] }
}
