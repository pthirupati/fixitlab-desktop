// Geometry of the AI datacenter building: floors, walls, doors, stairs, lift, rooms, racks, part and
// port positions, cable paths and walk collisions. Pure functions (metres, y up) testable without WebGL.
// +z is south (the entrance side); floor 0 is the ground floor, floor 1 holds the data hall and NOC.

export const EYE = 1.62
export const U = 0.04445
export const FLOOR_H = 4
export const RACK = { w: 0.6, d: 1.0, h: 2.1, base: 0.1 }
export const CHASSIS = { w: 0.48, d: 0.86 }
export const PLAYER_R = 0.22

/** Stair flight: climbs from zBottom (floor 0) to zTop (floor 1). */
export const STAIRS = { x1: 8.6, x2: 10.4, zBottom: -2, zTop: -8 }
export const LIFT = { x1: 12, x2: 14, z1: -12, z2: -9.6 }

// Wall helpers: hz = wall parallel to x at depth z; vt = parallel to z at x.
const hz = (x1, x2, z, extra) => ({ x: (x1 + x2) / 2, z, w: x2 - x1, d: 0.14, ...extra })
const vt = (z1, z2, x, extra) => ({ x, z: (z1 + z2) / 2, w: 0.14, d: z2 - z1, ...extra })
const rail = { rail: true }
const glass = { glass: true }

const lift = [hz(12, 14, -9.6)]

export const WALLS = [
  [ // ground floor
    hz(-14, 14, -12), vt(-12, 12, -14), vt(-12, 12, 14),
    hz(-14, -1.2, 12), hz(1.2, 14, 12), // entrance
    hz(-14, -10.2, 4), hz(-8.8, -0.9, 4), hz(0.9, 8.8, 4), hz(10.2, 14, 4), // corridor, south side
    hz(-14, -8.7, 1), hz(-7.3, 2.3, 1), hz(3.7, 9, 1), hz(13, 14, 1), // corridor, north side
    vt(4, 12, -5), vt(4, 12, 5), // lobby
    vt(-12, 1, -2), vt(-12, 1, 8), // power | cooling | stairwell
    vt(STAIRS.zTop, STAIRS.zBottom, STAIRS.x1, rail), vt(STAIRS.zTop, STAIRS.zBottom, STAIRS.x2, rail),
    hz(STAIRS.x1, STAIRS.x2, STAIRS.zTop), ...lift,
  ],
  [ // first floor
    hz(-14, 14, -12), hz(-14, 14, 12), vt(-12, 12, -14), vt(-12, 12, 14),
    vt(-12, -10.4, 8), vt(-9, 1.4, 8), vt(1.4, 4.2, 8, glass), vt(4.2, 5, 8), vt(6.4, 12, 8),
    hz(8, 11.3, -1.8), hz(12.7, 14, -1.8), // NOC front wall
    vt(-12, -9.7, -11.6), vt(-8.3, -6, -11.6), hz(-14, -11.6, -6), // meet-me room
    vt(STAIRS.zTop, STAIRS.zBottom, STAIRS.x1, rail), vt(STAIRS.zTop, STAIRS.zBottom, STAIRS.x2, rail),
    hz(STAIRS.x1, STAIRS.x2, STAIRS.zBottom, rail), ...lift,
  ],
]

/** Sliding doors. Badge doors stay shut until the visitor badge has been issued. */
export const DOORS = [
  { id: 'entrance', level: 0, x: 0, z: 12, w: 2.4, axis: 'x', badge: false, glass: true },
  { id: 'security', level: 0, x: 0, z: 4, w: 1.8, axis: 'x', badge: true },
  { id: 'store', level: 0, x: -9.5, z: 4, w: 1.4, axis: 'x', badge: true },
  { id: 'staging', level: 0, x: 9.5, z: 4, w: 1.4, axis: 'x', badge: true },
  { id: 'power', level: 0, x: -8, z: 1, w: 1.4, axis: 'x', badge: true },
  { id: 'cooling', level: 0, x: 3, z: 1, w: 1.4, axis: 'x', badge: true },
  { id: 'hall-rear', level: 1, x: 8, z: -9.7, w: 1.4, axis: 'z', badge: true },
  { id: 'hall-noc', level: 1, x: 8, z: 5.7, w: 1.4, axis: 'z', badge: true },
  { id: 'noc', level: 1, x: 12, z: -1.8, w: 1.4, axis: 'x', badge: true },
  { id: 'mmr', level: 1, x: -11.6, z: -9, w: 1.4, axis: 'z', badge: true },
]

export const BADGE_DESK = { x: 2.6, z: 8, w: 2.2, d: 0.8, level: 0 }

/** Furniture that blocks the way (the scene draws each according to its `kind`). */
export const FURNITURE = [
  { kind: 'reception', ...BADGE_DESK },
  { kind: 'security-desk', level: 0, x: -3.6, z: 5, w: 1.6, d: 0.6 },
  { kind: 'bench-seat', level: 0, x: -3.8, z: 8, w: 0.7, d: 3 },
  { kind: 'shelf', level: 0, x: -9, z: 8.2, w: 3.4, d: 0.6 },
  { kind: 'shelf', level: 0, x: -9, z: 10.4, w: 3.4, d: 0.6 },
  { kind: 'dock', level: 0, x: -12.9, z: 6.4, w: 1.6, d: 2.2 },
  { kind: 'staging', level: 0, x: 9.5, z: 10.4, w: 3.2, d: 0.8 },
  { kind: 'switchgear', level: 0, x: -13.3, z: -5.5, w: 0.8, d: 5 },
  { kind: 'battery', level: 0, x: -5, z: -11.3, w: 4.6, d: 0.8 },
  { kind: 'pumps', level: 0, x: 6.8, z: -6, w: 1.2, d: 4 },
  { kind: 'noc-desk', level: 1, x: 11, z: 4, w: 3.6, d: 0.8 },
  { kind: 'noc-desk', level: 1, x: 11, z: 7.4, w: 3.6, d: 0.8 },
  { kind: 'crash-cart', level: 1, x: 2.6, z: 1.6, w: 0.7, d: 0.55 },
  { kind: 'meet-me', level: 1, x: -13.6, z: -7.5, w: 0.4, d: 2.4 },
]

/** Room plant the learner can switch. `level` is the floor it stands on. */
export const PLANT = {
  'UPS-A': { level: 0, x: -11.4, z: -11.2, w: 1.6, d: 1, h: 2 },
  'UPS-B': { level: 0, x: -9.4, z: -11.2, w: 1.6, d: 1, h: 2 },
  'CRAC-1': { level: 1, x: -13.2, z: -3.4, w: 1, d: 2.2, h: 2.2, face: 1 },
  'CRAC-2': { level: 1, x: -13.2, z: 3.4, w: 1, d: 2.2, h: 2.2, face: 1 },
  'CHILLER-1': { level: 0, x: 0, z: -10.6, w: 2.4, d: 1.6, h: 1.9 },
  'CHILLER-2': { level: 0, x: 3.2, z: -10.6, w: 2.4, d: 1.6, h: 1.9 },
  GENERATOR: { level: 0, x: -10.5, z: 16, w: 3.6, d: 1.6, h: 2 },
  UTILITY: { level: 0, x: -13.6, z: -1.4, w: 0.5, d: 1.4, h: 1.8 },
}
/** Rack PDU breakers live on a panel in the power room. */
export const BREAKER_PANEL = { level: 0, x: -2.25, z: -6, w: 0.3, d: 3, h: 1.6 }

const ROW = { A: { z: -2, face: 1 }, B: { z: 2, face: -1 }, N: { z: -7.5, face: 1 } }
export const RACK_PITCH = 0.66
const row = (letter, count, live) => Array.from({ length: count }, (_, i) => ({
  id: `${letter}0${i + 1}`, x: -i * RACK_PITCH, z: ROW[letter].z, face: ROW[letter].face, live: i < live,
}))
export const RACKS = [...row('A', 9, 3), ...row('B', 9, 3), ...row('N', 4, 2)]

export const ROOMS = {
  entrance: { label: 'Outside entrance', level: 0, x: 0, z: 19.5, yaw: 0, pitch: 0.14 },
  reception: { label: 'Reception', level: 0, x: 0.4, z: 10.6, yaw: -0.7, pitch: -0.1 },
  store: { label: 'Parts store', level: 0, x: -6.4, z: 6.4, yaw: Math.PI * 0.62, pitch: -0.12, secure: true },
  dock: { label: 'Loading dock', level: 0, x: -10.4, z: 5.2, yaw: 1.95, pitch: -0.22, secure: true },
  power: { label: 'Power room', level: 0, x: -8, z: -1, yaw: 0.35, pitch: -0.08, secure: true },
  cooling: { label: 'Cooling plant', level: 0, x: 3, z: -1.5, yaw: 0, pitch: -0.08, secure: true },
  stairs: { label: 'Stairs and lift', level: 0, x: 10.8, z: 0.2, yaw: 0.35, pitch: 0.12, secure: true },
  hall: { label: 'Data hall', level: 1, x: 3.2, z: 0, yaw: Math.PI / 2, pitch: -0.1, secure: true },
  hot: { label: 'Hot aisle', level: 1, x: 2, z: -3.5, yaw: Math.PI / 2, pitch: -0.12, secure: true },
  network: { label: 'Network row', level: 1, x: -0.4, z: -5.4, yaw: 0, pitch: -0.14, secure: true },
  noc: { label: 'NOC room', level: 1, x: 11, z: 0.4, yaw: Math.PI, pitch: -0.14, secure: true },
  mmr: { label: 'Meet-me room', level: 1, x: -11.95, z: -6.4, yaw: 0.55, pitch: -0.12, secure: true },
  bays: { label: 'Your racks', level: 1, x: -0.7, z: 0.5, yaw: Math.PI / 2 - 0.55, pitch: -0.14, secure: true },
}

export const onStairs = (x, z) => x > STAIRS.x1 && x < STAIRS.x2 && z > STAIRS.zTop && z < STAIRS.zBottom
export const inLift = (x, z) => x > LIFT.x1 + 0.15 && x < LIFT.x2 && z > LIFT.z1 && z < LIFT.z2 - 0.1
export const levelOf = (y) => (y >= FLOOR_H / 2 ? 1 : 0)

/** Height of the floor under a walker who is currently at height y. */
export function floorHeight(x, z, y) {
  if (onStairs(x, z)) return FLOOR_H * ((STAIRS.zBottom - z) / (STAIRS.zBottom - STAIRS.zTop))
  return levelOf(y) * FLOOR_H
}

const box = (c) => ({ minX: c.x - c.w / 2, maxX: c.x + c.w / 2, minZ: c.z - c.d / 2, maxZ: c.z + c.d / 2 })
const doorBox = (d) => box({ x: d.x, z: d.z, w: d.axis === 'x' ? d.w : 0.14, d: d.axis === 'x' ? 0.14 : d.w })

const COLLIDERS = [0, 1].map((level) => [
  ...WALLS[level],
  ...FURNITURE.filter((f) => f.level === level),
  ...Object.values(PLANT).filter((p) => p.level === level),
  ...(level === 0 ? [BREAKER_PANEL] : RACKS.map((r) => ({ x: r.x, z: r.z, w: RACK.w, d: RACK.d }))),
  // the stair core is solid beside the flight
  { x: (8 + STAIRS.x1) / 2, z: (STAIRS.zTop + STAIRS.zBottom) / 2, w: STAIRS.x1 - 8, d: STAIRS.zBottom - STAIRS.zTop },
].map(box))

export function blocked(level, x, z, badge) {
  if (x < -13.75 || x > 13.75 || z < -11.75 || z > (level === 0 ? 22 : 11.75)) return true
  const hit = (c) => x > c.minX - PLAYER_R && x < c.maxX + PLAYER_R && z > c.minZ - PLAYER_R && z < c.maxZ + PLAYER_R
  return COLLIDERS[level].some(hit)
    || (!badge && DOORS.some((d) => d.level === level && d.badge && hit(doorBox(d))))
}

/** Move with wall sliding and stair climbing. Long steps are split so a slow frame
 *  cannot carry the walker through a thin wall. */
export function walkStep(pos, dx, dz, badge) {
  const n = Math.max(1, Math.ceil(Math.hypot(dx, dz) / 0.1))
  let { x, z, y = 0 } = pos
  for (let i = 0; i < n; i += 1) {
    if (!blocked(levelOf(y), x + dx / n, z, badge)) x += dx / n
    if (!blocked(levelOf(y), x, z + dz / n, badge)) z += dz / n
    y = floorHeight(x, z, y)
  }
  return { x, z, y }
}

/** Name of the area a walker stands in, for the HUD and the room sound. */
export function areaAt(x, z, y) {
  if (onStairs(x, z)) return 'stairs'
  if (inLift(x, z)) return 'lift'
  if (levelOf(y) === 1) {
    if (x > 8) return z > -1.8 ? 'noc' : 'stairs'
    if (x < -11.6 && z < -6) return 'mmr'
    return z < -5 ? 'network' : Math.abs(z) > 2.4 ? 'hot' : 'hall'
  }
  if (z > 12) return 'entrance'
  if (z > 4) return x < -5 ? (x < -11 ? 'dock' : 'store') : x > 5 ? 'staging' : 'reception'
  if (z > 1) return 'corridor'
  return x < -2 ? 'power' : x < 8 ? 'cooling' : 'stairs'
}

export const AREA_LABEL = {
  entrance: 'Outside', reception: 'Reception', store: 'Parts store', dock: 'Loading dock', staging: 'Staging room',
  corridor: 'Corridor', power: 'Power room', cooling: 'Cooling plant', stairs: 'Stairwell', lift: 'Lift',
  hall: 'Data hall, cold aisle', hot: 'Data hall, hot aisle', network: 'Network row', noc: 'NOC room', mmr: 'Meet-me room',
}

// ── devices ──────────────────────────────────────────────────────────────────
export const rackOf = (device) => RACKS.find((r) => r.id === device.rack)
export const deviceHeight = (device) => device.height * U - 0.006

/** Centre of a chassis: seated in its rack, or pulled out onto the service lift. */
export function deviceCenter(device, pulled = false) {
  const r = rackOf(device)
  const y = FLOOR_H + (pulled ? 0.86 + deviceHeight(device) / 2 : RACK.base + (device.u - 1) * U + deviceHeight(device) / 2)
  return [r.x, y, pulled ? r.z + r.face * 1.15 : r.z]
}

const spread = (i, n, width) => -width / 2 + (width / n) * (i + 0.5)

/** Position (relative to the chassis centre, front = +z) and size of part i of n of its kind. */
export function partBox(part, height, i, n) {
  const floor = -height / 2
  const fit = (w, h, d) => [w, Math.min(h, Math.max(0.012, height - 0.008)), d]
  const at = (x, z, size) => ({ pos: [x, floor + size[1] / 2 + 0.006, z], size })
  switch (part.kind) {
    case 'drive': {
      const cols = Math.min(n, 12)
      return at(spread(i % cols, cols, 0.44), 0.375 - Math.floor(i / cols) * 0.11, fit(Math.min(0.048, 0.4 / cols), 0.07, 0.09))
    }
    case 'fan': return at(spread(i, n, 0.46), n > 6 ? 0.265 : 0.2, fit(Math.min(0.07, 0.42 / n), 0.09, 0.06))
    case 'gpu': return at(spread(i % 4, 4, 0.45), i < 4 ? 0.14 : 0, fit(0.095, 0.08, 0.12))
    case 'cpu': return at(i ? 0.115 : -0.115, -0.15, fit(0.08, 0.05, 0.085))
    case 'dimm': {
      const channel = 'ABCDEFGH'.indexOf(part.slot[0])
      const k = (channel % 4) * 2 + (Number(part.slot[1]) - 1)
      const offset = k < 4 ? -0.1 + k * 0.014 : 0.058 + (k - 4) * 0.014
      return at((channel < 4 ? -0.115 : 0.115) + offset, -0.15, fit(0.008, 0.05, 0.1))
    }
    case 'nic': return at(spread(i, Math.max(n, 3), 0.4), -0.27, fit(0.06, 0.06, 0.08))
    case 'psu': return at(spread(i, Math.max(n, 4), 0.46), -0.375, fit(0.07, 0.07, 0.11))
    case 'controller': return at(i ? 0.115 : -0.115, -0.13, fit(0.2, 0.06, 0.26))
    case 'sfp': return at(spread(i % 16, 16, 0.44), 0.39 - Math.floor(i / 16) * 0.07, fit(0.022, 0.016, 0.055))
    case 'tapedrive': return at(i ? 0.12 : -0.12, 0.2, fit(0.19, 0.08, 0.22))
    case 'heatsink': {
      const size = fit(0.075, 0.022, 0.08)
      return { pos: [i ? 0.115 : -0.115, Math.min(height / 2 - size[1] / 2, floor + 0.068), -0.15], size }
    }
    case 'gpubase': return { pos: [0, floor + 0.003, 0.07], size: [CHASSIS.w - 0.04, 0.005, 0.28] }
    case 'nvswitch': return at(spread(i, 4, 0.45), -0.083, fit(0.06, 0.055, 0.04))
    case 'pcisw': return at(0, -0.215, fit(0.3, 0.018, 0.028))
    case 'bmcmod': return at(0.218, -0.15, fit(0.028, 0.05, 0.11))
    case 'dpu': return at(-0.218, -0.15, fit(0.028, 0.05, 0.11))
    // The board lies under everything; rails run along the outside; the cable arm hangs behind.
    case 'board': return { pos: [0, floor + 0.004, -0.06], size: [CHASSIS.w - 0.03, 0.006, 0.56] }
    case 'rail': return { pos: [(i ? 1 : -1) * (CHASSIS.w / 2 + 0.014), 0, 0], size: [0.018, Math.min(0.036, height - 0.006), CHASSIS.d - 0.04] }
    case 'cma': return { pos: [0, 0, -CHASSIS.d / 2 - 0.1], size: [CHASSIS.w - 0.05, 0.014, 0.03] }
    default: return at(0, 0, fit(0.05, 0.05, 0.05))
  }
}

/** Where each cable plugs into the rear of the chassis, relative to its centre. */
export function portLocal(device, cable) {
  const height = deviceHeight(device)
  const z = -CHASSIS.d / 2 - 0.012
  const same = device.cables.filter((c) => (c.type === 'power') === (cable.type === 'power'))
  const i = same.findIndex((c) => c.id === cable.id)
  const low = height < 0.06
  if (cable.type === 'power') return [spread(i, Math.max(same.length, 4), 0.46), low ? 0 : -height / 2 + 0.03, z]
  const x = spread(i, Math.max(same.length, 6), 0.4)
  return [low ? x * 0.5 : x, low ? 0 : height / 2 - 0.028, z]
}

export const worldPort = (device, cable, pulled = false) => {
  const r = rackOf(device)
  const c = deviceCenter(device, pulled)
  const local = portLocal(device, cable)
  // Racks in row B face the other way, so their local axes are turned round.
  return [c[0] + r.face * local[0], c[1] + local[1], c[2] + r.face * local[2]]
}

/** Polyline of a cable from the device port to where it goes (`peer` is the far device, if any).
 *  Unplugged cables hang from their far end down to the floor behind the rack. */
export function cablePath(device, cable, peer) {
  const r = rackOf(device)
  const port = worldPort(device, cable)
  const back = -r.face
  const k = device.cables.findIndex((c) => c.id === cable.id) * 0.011
  const rear = r.z + back * (RACK.d / 2 + 0.03)
  let far
  if (cable.type === 'power') {
    const side = (cable.to.endsWith('-A') ? -1 : 1) * r.face
    far = [[r.x + side * 0.24, port[1] - 0.07, rear], [r.x + side * 0.27, port[1] - 0.12, rear - back * 0.06]]
  } else {
    const tray = FLOOR_H + { infiniband: 2.78, ethernet: 2.68, fiber: 2.6, bmc: 2.52 }[cable.type]
    const exit = [r.x + 0.22 - k, port[1] + 0.02, rear + back * (0.03 + k)]
    const up = [exit[0], tray, exit[2]]
    if (!peer) {
      far = [exit, up, [-13.4, tray, -7.5]]
    } else {
      const p = rackOf(peer)
      const prear = p.z - p.face * (RACK.d / 2 + 0.06 + k)
      const py = deviceCenter(peer)[1]
      far = [exit, up, [p.x - 0.24 + k, tray, prear], [p.x - 0.24 + k, py, prear], [p.x - 0.2 + k, py, p.z - p.face * 0.46]]
    }
  }
  const out = [port[0], port[1], port[2] + back * 0.06]
  if (cable.connected) return [port, out, ...far]
  return [...far.slice(0, 2).reverse(), [port[0], FLOOR_H + 0.5, rear + back * (0.12 + k)], [port[0] + 0.05, FLOOR_H + 0.03, rear + back * (0.25 + k)]]
}

export const CABLE_COLOR = (cable) => {
  if (cable.type === 'power') return cable.to.endsWith('-A') ? '#c0392b' : '#2563eb'
  return { infiniband: '#12b886', ethernet: '#e2e8f0', fiber: '#22d3ee', bmc: '#f2c200' }[cable.type]
}

/** Camera pose for looking at one device: 'service' from above with it pulled out, 'rear' from behind. */
export function inspectPose(device, view) {
  const r = rackOf(device)
  if (view === 'rear') {
    const c = deviceCenter(device)
    return { pos: [c[0], c[1] + 0.2, c[2] - r.face * 1.3], look: [c[0], c[1] - 0.02, c[2]] }
  }
  const c = deviceCenter(device, true)
  return { pos: [c[0], c[1] + 0.95, c[2] + r.face * 0.55], look: [c[0], c[1], c[2] + r.face * 0.02] }
}
