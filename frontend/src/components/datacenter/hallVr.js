// Headset (WebXR) helpers for the walkable hall. Pure functions, so they are testable without a headset.
import { walkStep } from './aiHallLayout'

const DEAD_ZONE = 0.18
const WALK_SPEED = 1.8
export const SNAP = Math.PI / 6

export async function vrSupported(xr = globalThis.navigator?.xr) {
  try { return Boolean(await xr?.isSessionSupported?.('immersive-vr')) } catch { return false }
}

export async function arSupported(xr = globalThis.navigator?.xr) {
  try { return Boolean(await xr?.isSessionSupported?.('immersive-ar')) } catch { return false }
}

/** What a controller can do to the selected part, shown as buttons beside the machine inside the headset. */
export function vrMenuItems(hall, selection) {
  const device = hall.devices.find((d) => d.id === selection?.device)
  if (!device) return []
  const at = { server: device.id }
  const out = []
  const part = device.parts.find((p) => p.id === selection.part)
  const cable = device.cables.find((c) => c.id === selection.cable)
  if (part) out.push({ label: `${part.present ? 'Remove' : 'Fit'} ${part.slot}`, action: 'aihall_part', payload: { ...at, part: part.id, op: part.present ? 'remove' : 'install' } })
  if (cable) out.push({ label: `${cable.connected ? 'Unplug' : 'Plug in'} ${cable.port}`, action: 'aihall_cable', payload: { ...at, cable: cable.id, connected: !cable.connected } })
  out.push({ label: device.power === 'on' ? 'Power off' : 'Power on', action: 'aihall_power', payload: { ...at, op: device.power === 'on' ? 'off' : 'on' } })
  out.push({ label: device.lid_open ? 'Close lid' : 'Open lid', action: 'aihall_lid', payload: { server: device.id, open: !device.lid_open } })
  out.push({ label: hall.esd ? 'ESD strap off' : 'ESD strap on', action: 'aihall_esd', payload: { on: !hall.esd } })
  out.push({ label: 'Support bundle', action: 'aihall_diag', payload: at })
  out.push({ label: device.change === 'open' ? 'Close change' : 'Open change', action: 'aihall_change', payload: { ...at, op: device.change === 'open' ? 'close' : 'open' } })
  return out
}

/** Thumbstick walking relative to where the head points (yaw 0 looks towards -z). */
export function vrMove(pos, stickX, stickY, headYaw, dt, badge) {
  const side = Math.abs(stickX) > DEAD_ZONE ? stickX : 0
  const fwd = Math.abs(stickY) > DEAD_ZONE ? -stickY : 0
  if (!side && !fwd) return pos
  const step = WALK_SPEED * dt
  const sin = Math.sin(headYaw)
  const cos = Math.cos(headYaw)
  return walkStep(pos, (-sin * fwd + cos * side) * step, (-cos * fwd - sin * side) * step, badge)
}

/** One 30-degree turn per flick of the stick; it has to come back to the middle before the next. */
export function snapTurn(stickX, armed) {
  if (Math.abs(stickX) < 0.3) return { turn: 0, armed: true }
  if (!armed || Math.abs(stickX) < 0.7) return { turn: 0, armed }
  return { turn: stickX > 0 ? -SNAP : SNAP, armed: false }
}
